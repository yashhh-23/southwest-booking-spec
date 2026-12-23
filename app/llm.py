import json
import logging
from openai import OpenAI
from app.config import get_settings
from app.models import Booking, FlightAvailability, RebookingSuggestion
from app.prompt import SYSTEM_PROMPT, build_user_prompt
from app.rules import (
    _add_flight_flags,
    _check_onward_connection,
    _collect_booking_flags,
    build_deterministic_suggestion,
    build_doc_line,
    validate_suggestion,
)

logger = logging.getLogger(__name__)


def _apply_guardrails(booking: Booking, parsed: dict) -> dict:
    parsed["booking_id"] = booking.booking_id
    parsed["waiver_eligible"] = booking.waiver_eligible
    parsed["party_size"] = booking.party_size
    parsed["requires_agent_confirmation"] = True

    doc_line = build_doc_line(booking)
    for leg in parsed.get("legs") or []:
        leg["documentation_line"] = doc_line if booking.waiver_eligible else None
        leg["delayed_flag"] = leg.get("flight_status") == "delayed"

    pricing = parsed.get("pricing") or {}
    pricing["fare_paid_usd"] = booking.fare_paid_usd
    if booking.waiver_eligible:
        pricing["fare_difference_usd"] = 0.0
        pricing["change_fee_usd"] = 0.0
    parsed["pricing"] = pricing
    return parsed


def _merge_rule_flags(
    booking: Booking,
    suggestion: RebookingSuggestion,
    by_no: dict[str, FlightAvailability],
    all_flights: list[FlightAvailability],
) -> None:
    """Ensure LLM outputs always carry identical booking, delay, weather, adjacency, and onward flags."""
    required_flags = _collect_booking_flags(booking, all_flights)
    for leg in suggestion.legs:
        flight = by_no.get(leg.flight_no)
        if flight:
            _add_flight_flags(required_flags, flight, leg.passengers_assigned)
        _check_onward_connection(required_flags, booking, leg, all_flights)

    existing = list(suggestion.flags or [])
    for flag in required_flags:
        if flag not in existing:
            existing.append(flag)
    suggestion.flags = existing


def generate_llm_suggestion(
    booking: Booking,
    candidates: list[FlightAvailability],
    all_route_flights: list[FlightAvailability],
    all_flights: list[FlightAvailability] | None = None,
) -> tuple[RebookingSuggestion, str]:
    lookup_flights = all_flights if all_flights is not None else all_route_flights
    settings = get_settings()
    client = OpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )

    try:
        response = client.chat.completions.create(
            model=settings.openrouter_model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_user_prompt(booking, candidates)},
            ],
        )
        raw = response.choices[0].message.content or "{}"
        parsed = _apply_guardrails(booking, json.loads(raw))
        suggestion = RebookingSuggestion.model_validate(parsed)

        is_valid, reason = validate_suggestion(booking, candidates, suggestion)
        if not is_valid:
            logger.warning("Rejected LLM suggestion for %s: %s", booking.booking_id, reason)
            fallback = build_deterministic_suggestion(
                booking, all_route_flights, all_flights=lookup_flights
            )
            fallback.flags.append(f"LLM_GUARDRAIL_OVERRIDE: {reason}")
            fallback.model_name = f"{settings.openrouter_model}+rules-guardrail"
            return fallback, fallback.model_name

        # Hydrate authoritative flight numbers/seat counts from candidate records
        by_no = {f.flight_no: f for f in candidates}
        for leg in suggestion.legs:
            flight = by_no[leg.flight_no]
            leg.origin_airport = flight.origin_airport
            leg.destination_airport = flight.destination_airport
            leg.departure_datetime = flight.departure_datetime
            leg.arrival_datetime = flight.arrival_datetime
            leg.fare_class_open = flight.fare_class_open
            leg.flight_status = flight.flight_status
            leg.delayed_flag = flight.flight_status == "delayed"
            leg.weather_risk_flag = flight.weather_risk_flag
            leg.open_seats_total = flight.open_seats_total
            leg.open_seats_adjacent_max = flight.open_seats_adjacent_max
            leg.seated_together = flight.open_seats_adjacent_max >= leg.passengers_assigned

        # Merge rules-engine safety flags (infant, delayed, weather, adjacency, onward connection)
        _merge_rule_flags(booking, suggestion, by_no, lookup_flights)

        suggestion.model_name = settings.openrouter_model
        return suggestion, settings.openrouter_model
    except Exception as exc:
        logger.exception("OpenRouter call failed for %s: %s", booking.booking_id, exc)
        fallback = build_deterministic_suggestion(
            booking, all_route_flights, all_flights=lookup_flights
        )
        fallback.flags.append(f"MODEL_FALLBACK: OpenRouter unavailable ({type(exc).__name__}).")
        fallback.model_name = "rules-engine-fallback"
        return fallback, fallback.model_name
