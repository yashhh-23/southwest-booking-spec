from datetime import datetime, date
from typing import Optional
from app.models import Booking, FlightAvailability, PricingInfo, RebookingSuggestion, SuggestedLeg

WAIVER_WINDOW_START = date(2026, 11, 18)
WAIVER_WINDOW_END = date(2026, 11, 23)
WAIVER_DOC_PREFIX = "STORM WAIVER DEN NOV26"

AGENT_CHECKLIST = [
    "Confirm customer accepts the rebooking, including each split leg.",
    "Confirm the request is in scope (18–23 Nov 2026, original airport pair) or routed to Revenue Management.",
    "Record the documentation line on each flight (waiver-eligible bookings only).",
    "Verify the quoted fare position matches the Bulletin text, not memory.",
]


def parse_dt(value: str) -> datetime:
    cleaned = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    return dt.replace(tzinfo=None)


def build_doc_line(booking: Booking) -> Optional[str]:
    if not booking.waiver_eligible:
        return None
    return f"{WAIVER_DOC_PREFIX} - {booking.cancelled_flight_no}"


def is_out_of_scope(
    booking: Booking,
    requested_departure_date: Optional[str] = None,
    requested_origin_airport: Optional[str] = None,
    requested_destination_airport: Optional[str] = None,
) -> Optional[str]:
    if requested_departure_date:
        req_date = date.fromisoformat(requested_departure_date[:10])
        if req_date < WAIVER_WINDOW_START or req_date > WAIVER_WINDOW_END:
            return (
                f"Requested travel date {req_date.isoformat()} is outside the waiver window "
                f"({WAIVER_WINDOW_START.isoformat()} to {WAIVER_WINDOW_END.isoformat()})."
            )
    if requested_origin_airport and requested_origin_airport.upper() != booking.origin_airport.upper():
        return (
            f"Requested origin {requested_origin_airport.upper()} differs from original "
            f"{booking.origin_airport.upper()}."
        )
    if requested_destination_airport and requested_destination_airport.upper() != booking.destination_airport.upper():
        return (
            f"Requested destination {requested_destination_airport.upper()} differs from original "
            f"{booking.destination_airport.upper()}."
        )
    return None


def filter_candidate_flights(
    booking: Booking, flights: list[FlightAvailability]
) -> list[FlightAvailability]:
    earliest = parse_dt(booking.earliest_acceptable_departure)
    candidates: list[FlightAvailability] = []

    for f in flights:
        if f.origin_airport.upper() != booking.origin_airport.upper():
            continue
        if f.destination_airport.upper() != booking.destination_airport.upper():
            continue
        if f.flight_status == "cancelled":
            continue
        if f.open_seats_total <= 0:
            continue

        dep = parse_dt(f.departure_datetime)
        if dep.date() < WAIVER_WINDOW_START or dep.date() > WAIVER_WINDOW_END:
            continue
        if dep < earliest:
            continue

        candidates.append(f)

    candidates.sort(
        key=lambda f: (
            parse_dt(f.departure_datetime),
            f.flight_status == "delayed",
            f.weather_risk_flag,
        )
    )
    return candidates


def build_pricing(booking: Booking) -> PricingInfo:
    if booking.waiver_eligible:
        return PricingInfo(
            fare_paid_usd=booking.fare_paid_usd,
            fare_difference_usd=0.0,
            change_fee_usd=0.0,
            rule_basis=(
                "R8/R9 — Waiver eligible: fare_paid_usd carries over, no fare difference in either "
                "direction, fare class may differ, no change fee."
            ),
        )
    return PricingInfo(
        fare_paid_usd=booking.fare_paid_usd,
        fare_difference_usd=None,
        change_fee_usd=0.0,
        rule_basis=(
            f"R10/R13 — Non-covered booking ({booking.fare_class}): Section 4 change and "
            "fare-difference rules apply by fare_class; never record the waiver documentation line."
        ),
    )


def _seating_note(flight: FlightAvailability, assigned: int) -> str:
    if flight.open_seats_adjacent_max >= assigned:
        return (
            f"{flight.open_seats_total} open seats total, up to {flight.open_seats_adjacent_max} "
            f"adjacent — accommodates {assigned} passenger(s) together (no specific seat numbers assigned)."
        )
    return (
        f"{flight.open_seats_total} open seats total, max {flight.open_seats_adjacent_max} adjacent — "
        f"cannot confirm all {assigned} seated together; do not promise seat moves."
    )


def _make_leg(booking: Booking, flight: FlightAvailability, assigned: int) -> SuggestedLeg:
    return SuggestedLeg(
        flight_no=flight.flight_no,
        origin_airport=flight.origin_airport,
        destination_airport=flight.destination_airport,
        departure_datetime=flight.departure_datetime,
        arrival_datetime=flight.arrival_datetime,
        passengers_assigned=assigned,
        fare_class_open=flight.fare_class_open,
        flight_status=flight.flight_status,
        delayed_flag=(flight.flight_status == "delayed"),
        weather_risk_flag=flight.weather_risk_flag,
        open_seats_total=flight.open_seats_total,
        open_seats_adjacent_max=flight.open_seats_adjacent_max,
        seating_note=_seating_note(flight, assigned),
        documentation_line=build_doc_line(booking),
    )


def build_deterministic_suggestion(
    booking: Booking,
    flights: list[FlightAvailability],
    requested_departure_date: Optional[str] = None,
    requested_origin_airport: Optional[str] = None,
    requested_destination_airport: Optional[str] = None,
) -> RebookingSuggestion:
    oos_reason = is_out_of_scope(
        booking,
        requested_departure_date=requested_departure_date,
        requested_origin_airport=requested_origin_airport,
        requested_destination_airport=requested_destination_airport,
    )
    if oos_reason:
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            status="out_of_scope",
            route_to_revenue_management=True,
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=False,
            legs=[],
            pricing=build_pricing(booking),
            flags=[f"OUT_OF_SCOPE: {oos_reason}"],
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=["R2", "R3", "R4", "R7"],
            rationale=f"Do not offer rebooking. Route to Revenue Management. {oos_reason}",
        )

    candidates = filter_candidate_flights(booking, flights)
    if not candidates:
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            status="no_inventory",
            route_to_revenue_management=False,
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=False,
            legs=[],
            pricing=build_pricing(booking),
            flags=["NO_CANDIDATE_FLIGHTS: No non-cancelled flights match R3–R6 with open seats."],
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=["R2", "R3", "R4", "R5", "R6"],
            rationale="No flights in the 18–23 Nov 2026 waiver window matched route, status, earliest departure, and seat availability.",
        )

    flags: list[str] = []
    if booking.agent_note:
        flags.append(f"AGENT_NOTE: {booking.agent_note}")
    if booking.needs_wheelchair_assist:
        flags.append("WHEELCHAIR_ASSIST_REQUIRED")
    if booking.travels_with_infant:
        flags.append("TRAVELS_WITH_INFANT")

    # 1. Prefer a single flight that seats the whole party together (total & adjacent)
    full_adj = [
        f
        for f in candidates
        if f.open_seats_total >= booking.party_size and f.open_seats_adjacent_max >= booking.party_size
    ]
    if full_adj:
        chosen = full_adj[0]
        if chosen.flight_status == "delayed":
            flags.append(f"DELAYED_FLIGHT: {chosen.flight_no} is currently delayed (R14).")
        if chosen.weather_risk_flag:
            flags.append(f"WEATHER_RISK: {chosen.flight_no} has weather_risk_flag=true.")
        rules = ["R2", "R3", "R4", "R5", "R6"] + (["R8", "R9", "R12"] if booking.waiver_eligible else ["R10", "R13"])
        if chosen.flight_status == "delayed":
            rules.append("R14")
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            status="proposed",
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=False,
            legs=[_make_leg(booking, chosen, booking.party_size)],
            pricing=build_pricing(booking),
            flags=flags,
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=rules,
            rationale=f"Selected earliest valid single flight {chosen.flight_no} fitting all {booking.party_size} passenger(s) with sufficient adjacent seats.",
        )

    # 2. Next prefer a single flight with enough total seats (flagging adjacency limit)
    single_total = [f for f in candidates if f.open_seats_total >= booking.party_size]
    if single_total:
        chosen = max(single_total, key=lambda f: (f.open_seats_adjacent_max, -parse_dt(f.departure_datetime).timestamp()))
        flags.append(
            f"ADJACENCY_LIMIT: {chosen.flight_no} has {chosen.open_seats_total} total open seats "
            f"but max {chosen.open_seats_adjacent_max} adjacent for party of {booking.party_size}."
        )
        if chosen.flight_status == "delayed":
            flags.append(f"DELAYED_FLIGHT: {chosen.flight_no} is currently delayed (R14).")
        if chosen.weather_risk_flag:
            flags.append(f"WEATHER_RISK: {chosen.flight_no} has weather_risk_flag=true.")
        rules = ["R2", "R3", "R4", "R5", "R6"] + (["R8", "R9", "R12"] if booking.waiver_eligible else ["R10", "R13"])
        if chosen.flight_status == "delayed":
            rules.append("R14")
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            status="proposed",
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=False,
            legs=[_make_leg(booking, chosen, booking.party_size)],
            pricing=build_pricing(booking),
            flags=flags,
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=rules,
            rationale=(
                f"No flight has {booking.party_size} adjacent seats together. Selected {chosen.flight_no} "
                f"with {chosen.open_seats_total} total seats (max {chosen.open_seats_adjacent_max} adjacent) "
                "and flagged adjacency limit without promising seat moves."
            ),
        )

    # 3. Split party keeping the largest group together (R11)
    by_capacity = sorted(
        candidates,
        key=lambda f: (
            -f.open_seats_total,
            -f.open_seats_adjacent_max,
            f.flight_status == "delayed",
            parse_dt(f.departure_datetime),
        ),
    )
    remaining = booking.party_size
    legs: list[SuggestedLeg] = []
    for f in by_capacity:
        if remaining <= 0:
            break
        take = min(remaining, f.open_seats_total)
        legs.append(_make_leg(booking, f, take))
        if f.flight_status == "delayed":
            flags.append(f"DELAYED_FLIGHT: {f.flight_no} is currently delayed (R14).")
        if f.weather_risk_flag:
            flags.append(f"WEATHER_RISK: {f.flight_no} has weather_risk_flag=true.")
        if f.open_seats_adjacent_max < take:
            flags.append(
                f"ADJACENCY_LIMIT: {f.flight_no} has max {f.open_seats_adjacent_max} adjacent "
                f"for {take} assigned passenger(s)."
            )
        remaining -= take

    if remaining > 0:
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            status="no_inventory",
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=True,
            legs=legs,
            pricing=build_pricing(booking),
            flags=flags + [f"INSUFFICIENT_TOTAL_INVENTORY: {remaining} passenger(s) could not be placed."],
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=["R2", "R3", "R4", "R5", "R6", "R11"],
            rationale=f"Even splitting across all valid flights leaves {remaining} passenger(s) unplaced.",
        )

    split_summary = " + ".join(f"{leg.passengers_assigned} on {leg.flight_no}" for leg in legs)
    flags.append(f"SPLIT_PARTY: Proposed split ({split_summary}). Customer must confirm each split leg.")
    rules = ["R2", "R3", "R4", "R5", "R6", "R11"] + (["R8", "R9", "R12"] if booking.waiver_eligible else ["R10", "R13"])
    if any(leg.delayed_flag for leg in legs):
        rules.append("R14")

    return RebookingSuggestion(
        booking_id=booking.booking_id,
        status="proposed",
        waiver_eligible=booking.waiver_eligible,
        party_size=booking.party_size,
        is_split=True,
        legs=legs,
        pricing=build_pricing(booking),
        flags=flags,
        agent_checklist=AGENT_CHECKLIST,
        rules_cited=rules,
        rationale=(
            f"No single flight can seat all {booking.party_size} passengers. Proposed split keeping the "
            f"largest group together ({split_summary}). Each leg passes R3–R6"
            + (" and carries the waiver documentation line (R12)." if booking.waiver_eligible else ".")
        ),
    )
