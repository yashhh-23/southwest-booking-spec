from datetime import date, datetime
from typing import Optional
from app.models import (
    Booking,
    FlightAvailability,
    PricingInfo,
    RebookingSuggestion,
    SuggestedLeg,
)

WAIVER_WINDOW_START = date(2026, 11, 18)
WAIVER_WINDOW_END = date(2026, 11, 23)
WAIVER_DOC_PREFIX = "STORM WAIVER DEN NOV26"

AGENT_CHECKLIST = [
    "Confirm customer accepts the rebooking, including each split leg.",
    "Confirm the request is in scope (18-23 Nov 2026, original airport pair) or routed to Revenue Management.",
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


MINIMUM_CONNECTION_MINUTES = 45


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

    # Prefer on-time (scheduled) flights before delayed flights (R14), then no weather risk, then earliest departure
    candidates.sort(
        key=lambda f: (
            f.flight_status == "delayed",
            f.weather_risk_flag,
            parse_dt(f.departure_datetime),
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


def _seating_note(flight: FlightAvailability, assigned: int, includes_lead: bool) -> str:
    lead_note = " (includes lead passenger)" if includes_lead else ""
    if flight.open_seats_adjacent_max >= assigned:
        if assigned == 1:
            return f"{flight.open_seats_total} open seats total, max {flight.open_seats_adjacent_max} adjacent — single seat assigned{lead_note}."
        return (
            f"{flight.open_seats_total} open seats total, max {flight.open_seats_adjacent_max} adjacent — "
            f"{assigned} passengers seated together{lead_note}. No seat numbers assigned."
        )
    return (
        f"{flight.open_seats_total} open seats total, max {flight.open_seats_adjacent_max} adjacent — "
        f"cannot seat all {assigned} together{lead_note}; do not promise seat moves."
    )


def _make_leg(
    booking: Booking,
    flight: FlightAvailability,
    assigned: int,
    includes_lead: bool = False,
) -> SuggestedLeg:
    return SuggestedLeg(
        flight_no=flight.flight_no,
        origin_airport=flight.origin_airport,
        destination_airport=flight.destination_airport,
        departure_datetime=flight.departure_datetime,
        arrival_datetime=flight.arrival_datetime,
        passengers_assigned=assigned,
        includes_lead_passenger=includes_lead,
        seated_together=(flight.open_seats_adjacent_max >= assigned),
        fare_class_open=flight.fare_class_open,
        flight_status=flight.flight_status,
        delayed_flag=(flight.flight_status == "delayed"),
        weather_risk_flag=flight.weather_risk_flag,
        open_seats_total=flight.open_seats_total,
        open_seats_adjacent_max=flight.open_seats_adjacent_max,
        seating_note=_seating_note(flight, assigned, includes_lead),
        documentation_line=build_doc_line(booking),
    )


def _collect_booking_flags(
    booking: Booking,
    all_flights: Optional[list[FlightAvailability]] = None,
) -> list[str]:
    flags: list[str] = []
    if booking.agent_note:
        flags.append(f"AGENT_NOTE: {booking.agent_note}")
    if booking.needs_wheelchair_assist:
        flags.append("WHEELCHAIR_ASSIST_REQUIRED")
    if booking.travels_with_infant:
        flags.append(
            "TRAVELS_WITH_INFANT: Spec does not specify lap infant vs. ticketed seat — "
            "confirm with customer before confirming (do not place an unaccompanied infant on a split leg)."
        )
    if booking.onward_connection_flight_no:
        onward = next(
            (f for f in (all_flights or []) if f.flight_no == booking.onward_connection_flight_no),
            None,
        )
        if onward is None:
            flags.append(
                f"ONWARD_CONNECTION_UNVERIFIED: {booking.onward_connection_flight_no} "
                "is not in flight_availability; agent must confirm the new arrival leaves sufficient connection time."
            )
    return flags


def _check_onward_connection(
    flags: list[str],
    booking: Booking,
    leg: SuggestedLeg,
    all_flights: Optional[list[FlightAvailability]] = None,
) -> None:
    if not booking.onward_connection_flight_no or not all_flights:
        return
    onward = next(
        (f for f in all_flights if f.flight_no == booking.onward_connection_flight_no),
        None,
    )
    if onward is None:
        return
    arr = parse_dt(leg.arrival_datetime)
    onward_dep = parse_dt(onward.departure_datetime)
    buffer_mins = int((onward_dep - arr).total_seconds() // 60)
    if buffer_mins < MINIMUM_CONNECTION_MINUTES:
        flags.append(
            f"ONWARD_CONNECTION_MISSED: {leg.flight_no} arrives {leg.arrival_datetime} leaving "
            f"{buffer_mins} min before {onward.flight_no} departs {onward.departure_datetime} "
            f"(minimum {MINIMUM_CONNECTION_MINUTES} min required)."
        )


def _add_flight_flags(flags: list[str], flight: FlightAvailability, assigned: int) -> None:
    if flight.flight_status == "delayed":
        flags.append(f"DELAYED_FLIGHT: {flight.flight_no} is currently delayed (R14).")
    if flight.weather_risk_flag:
        flags.append(f"WEATHER_RISK: {flight.flight_no} has weather_risk_flag=true.")
    if flight.open_seats_adjacent_max < assigned:
        flags.append(
            f"ADJACENCY_LIMIT: {flight.flight_no} has max {flight.open_seats_adjacent_max} adjacent "
            f"for {assigned} assigned passenger(s)."
        )


def _build_split_legs(
    booking: Booking, candidates: list[FlightAvailability]
) -> Optional[list[tuple[FlightAvailability, int, bool]]]:
    """
    Build a split across distinct valid flights (each passing R3-R6).
    Maximizes the adjacent block kept together with the lead passenger
    (e.g., for party_size=4 when best flight has open_seats_adjacent_max=3,
    assigns 3 incl. lead passenger on that flight and 1 on another valid flight).
    Never assigns more passengers than a flight's open_seats_total.
    """
    primary_pool = sorted(
        candidates,
        key=lambda f: (
            -min(booking.party_size - 1, f.open_seats_adjacent_max, f.open_seats_total),
            f.flight_status == "delayed",
            f.weather_risk_flag,
            parse_dt(f.departure_datetime),
        ),
    )

    for primary in primary_pool:
        primary_block = min(
            booking.party_size - 1,
            max(1, primary.open_seats_adjacent_max),
            primary.open_seats_total,
        )
        if primary_block <= 0:
            continue

        remaining = booking.party_size - primary_block
        others = [f for f in candidates if f.flight_no != primary.flight_no]
        # Prefer flights that can seat the remaining group together, on time, closest to the primary flight
        primary_ts = parse_dt(primary.departure_datetime).timestamp()
        others.sort(
            key=lambda f: (
                0 if f.open_seats_adjacent_max >= remaining and f.open_seats_total >= remaining else 1,
                0 if f.open_seats_total >= remaining else 1,
                f.flight_status == "delayed",
                f.weather_risk_flag,
                abs(parse_dt(f.departure_datetime).timestamp() - primary_ts),
                parse_dt(f.departure_datetime),
            )
        )

        plan: list[tuple[FlightAvailability, int, bool]] = [(primary, primary_block, True)]
        left = remaining
        for f in others:
            if left <= 0:
                break
            take = min(left, max(1, f.open_seats_adjacent_max), f.open_seats_total)
            plan.append((f, take, False))
            left -= take

        if left > 0:
            # Second pass allowing non-adjacent seats on already-open other flights if total seats exist
            used_extra = {f.flight_no: qty for f, qty, _ in plan}
            for f in others:
                if left <= 0:
                    break
                spare = f.open_seats_total - used_extra.get(f.flight_no, 0)
                if spare <= 0:
                    continue
                add = min(left, spare)
                for idx, (pf, pqty, plead) in enumerate(plan):
                    if pf.flight_no == f.flight_no:
                        plan[idx] = (pf, pqty + add, plead)
                        break
                else:
                    plan.append((f, add, False))
                used_extra[f.flight_no] = used_extra.get(f.flight_no, 0) + add
                left -= add

        if left == 0:
            return plan

    return None


def build_deterministic_suggestion(
    booking: Booking,
    flights: list[FlightAvailability],
    requested_departure_date: Optional[str] = None,
    requested_origin_airport: Optional[str] = None,
    requested_destination_airport: Optional[str] = None,
    all_flights: Optional[list[FlightAvailability]] = None,
) -> RebookingSuggestion:
    lookup_flights = all_flights if all_flights is not None else flights
    oos_reason = is_out_of_scope(
        booking,
        requested_departure_date=requested_departure_date,
        requested_origin_airport=requested_origin_airport,
        requested_destination_airport=requested_destination_airport,
    )
    if oos_reason:
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            suggestion_status="no_option_found",
            route_to_revenue_management=True,
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=False,
            legs=[],
            pricing=build_pricing(booking),
            flags=[f"OUT_OF_SCOPE: {oos_reason}"],
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=["R2", "R3", "R4", "R7"],
            rationale=f"No flight met the waiver rules. Route to Revenue Management. {oos_reason}",
            model_name="rules-engine",
        )

    candidates = filter_candidate_flights(booking, flights)
    flags = _collect_booking_flags(booking, lookup_flights)

    if not candidates:
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            suggestion_status="no_option_found",
            route_to_revenue_management=False,
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=False,
            legs=[],
            pricing=build_pricing(booking),
            flags=flags + ["NO_CANDIDATE_FLIGHTS: No non-cancelled flights match R3-R6 with open seats."],
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=["R2", "R3", "R4", "R5", "R6"],
            rationale="No flight met the rules for this route, departure floor, waiver window (18-23 Nov 2026), and seat availability.",
            model_name="rules-engine",
        )

    # 1. Single flight that seats the entire party together (open_seats_total AND open_seats_adjacent_max >= party_size)
    full_adj = [
        f
        for f in candidates
        if f.open_seats_total >= booking.party_size and f.open_seats_adjacent_max >= booking.party_size
    ]
    if full_adj:
        chosen = full_adj[0]
        leg = _make_leg(booking, chosen, booking.party_size, includes_lead=True)
        _add_flight_flags(flags, chosen, booking.party_size)
        _check_onward_connection(flags, booking, leg, lookup_flights)
        rules = ["R2", "R3", "R4", "R5", "R6"] + (
            ["R8", "R9", "R12"] if booking.waiver_eligible else ["R10", "R13"]
        )
        if chosen.flight_status == "delayed":
            rules.append("R14")
            rationale = (
                f"Selected {chosen.flight_no} ({chosen.open_seats_total} open, {chosen.open_seats_adjacent_max} adjacent). "
                "Note: this flight is currently DELAYED (R14) — no on-time flight met the route, departure, and seat rules; "
                "agent must weigh delay risk before confirming."
            )
        else:
            rationale = (
                f"Earliest on-time valid flight {chosen.flight_no} has {chosen.open_seats_total} open seats "
                f"({chosen.open_seats_adjacent_max} adjacent) and meets route, status, and departure rules."
            )
        return RebookingSuggestion(
            booking_id=booking.booking_id,
            suggestion_status="ready_to_confirm",
            waiver_eligible=booking.waiver_eligible,
            party_size=booking.party_size,
            is_split=False,
            legs=[leg],
            pricing=build_pricing(booking),
            flags=flags,
            agent_checklist=AGENT_CHECKLIST,
            rules_cited=rules,
            rationale=rationale,
            model_name="rules-engine",
        )

    # 2. Party > 1 and no single flight fits everyone side by side -> split party (R11)
    #    NEVER put all 4 on a flight whose open_seats_adjacent_max is 3.
    if booking.party_size > 1:
        split_plan = _build_split_legs(booking, candidates)
        if split_plan:
            legs: list[SuggestedLeg] = []
            for f, assigned, includes_lead in split_plan:
                leg = _make_leg(booking, f, assigned, includes_lead=includes_lead)
                legs.append(leg)
                _add_flight_flags(flags, f, assigned)
                _check_onward_connection(flags, booking, leg, lookup_flights)

            split_summary = " + ".join(
                f"{leg.passengers_assigned}{' (incl. lead)' if leg.includes_lead_passenger else ''} on {leg.flight_no}"
                for leg in legs
            )
            flags.append(
                f"SPLIT_PARTY: Proposed split ({split_summary}). Do not auto-confirm; customer must accept each leg."
            )
            rules = ["R2", "R3", "R4", "R5", "R6", "R11"] + (
                ["R8", "R9", "R12"] if booking.waiver_eligible else ["R10", "R13"]
            )
            delayed_legs = [leg.flight_no for leg in legs if leg.delayed_flag]
            if delayed_legs:
                rules.append("R14")

            lead_leg = legs[0]
            delay_note = (
                f" Caution: {', '.join(delayed_legs)} currently DELAYED (R14); weigh risk before confirming."
                if delayed_legs
                else ""
            )
            return RebookingSuggestion(
                booking_id=booking.booking_id,
                suggestion_status="split_party_confirm",
                waiver_eligible=booking.waiver_eligible,
                party_size=booking.party_size,
                is_split=True,
                legs=legs,
                pricing=build_pricing(booking),
                flags=flags,
                agent_checklist=AGENT_CHECKLIST,
                rules_cited=rules,
                rationale=(
                    f"No single flight has {booking.party_size} adjacent seats together. Placed {lead_leg.passengers_assigned} "
                    f"(including lead passenger) on {lead_leg.flight_no} (max {lead_leg.open_seats_adjacent_max} adjacent) "
                    f"and split the remaining {booking.party_size - lead_leg.passengers_assigned} onto valid flight(s) "
                    f"passing the same departure, status, seat, and waiver rules.{delay_note}"
                ),
                model_name="rules-engine",
            )

    # 3. No valid single flight or valid split covers the full party
    return RebookingSuggestion(
        booking_id=booking.booking_id,
        suggestion_status="no_option_found",
        route_to_revenue_management=False,
        waiver_eligible=booking.waiver_eligible,
        party_size=booking.party_size,
        is_split=False,
        legs=[],
        pricing=build_pricing(booking),
        flags=flags + [
            f"INSUFFICIENT_INVENTORY: Could not seat all {booking.party_size} passenger(s) across valid flights."
        ],
        agent_checklist=AGENT_CHECKLIST,
        rules_cited=["R2", "R3", "R4", "R5", "R6", "R11"],
        rationale=(
            f"No flight or valid split met the rules to seat all {booking.party_size} passenger(s) "
            "between 18-23 Nov 2026."
        ),
        model_name="rules-engine",
    )


def _format_gap(seconds: float) -> str:
    total_mins = int(round(abs(seconds) / 60))
    days, rem = divmod(total_mins, 1440)
    hours, mins = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days} day" if days == 1 else f"{days} days")
    if hours:
        parts.append(f"{hours} hr" if hours == 1 else f"{hours} hrs")
    if not days and (mins or not parts):
        parts.append(f"{mins} min" if mins == 1 else f"{mins} mins")
    return " ".join(parts)


def validate_suggestion(
    booking: Booking,
    candidates: list[FlightAvailability],
    suggestion: RebookingSuggestion,
) -> tuple[bool, Optional[str]]:
    """Verify an LLM suggestion obeys every hard rule without mutating it."""
    by_no = {f.flight_no: f for f in candidates}

    if suggestion.suggestion_status == "no_option_found":
        if suggestion.legs:
            return False, "no_option_found suggestion must not include flight legs."
        det = build_deterministic_suggestion(booking, candidates)
        if det.suggestion_status != "no_option_found":
            return False, (
                f"LLM returned no_option_found, but valid option exists ({det.suggestion_status})."
            )
        return True, None

    if not suggestion.legs:
        return False, "Missing legs for non-empty suggestion status."

    seen: set[str] = set()
    total_assigned = 0
    for leg in suggestion.legs:
        flight = by_no.get(leg.flight_no)
        if not flight:
            return False, f"Flight {leg.flight_no} is not in R3-R6 candidate list."
        if leg.flight_no in seen:
            return False, f"Duplicate flight {leg.flight_no} in split legs."
        seen.add(leg.flight_no)
        if leg.passengers_assigned <= 0 or leg.passengers_assigned > flight.open_seats_total:
            return (
                False,
                f"Flight {leg.flight_no} assigned {leg.passengers_assigned} > open_seats_total {flight.open_seats_total}.",
            )
        total_assigned += leg.passengers_assigned

    if total_assigned != booking.party_size:
        return False, f"Assigned passenger sum {total_assigned} != party_size {booking.party_size}."

    # Critical handoff check: never cram a party into a single flight whose adjacent block is smaller
    if len(suggestion.legs) == 1:
        only_leg = suggestion.legs[0]
        flight = by_no[only_leg.flight_no]
        if flight.open_seats_adjacent_max < booking.party_size:
            return False, (
                f"Single flight {flight.flight_no} has only {flight.open_seats_adjacent_max} adjacent seats "
                f"for party_size {booking.party_size}; must split instead."
            )
        if suggestion.suggestion_status != "ready_to_confirm":
            return False, f"Single valid flight must have status ready_to_confirm, got {suggestion.suggestion_status}."
    else:
        if suggestion.suggestion_status != "split_party_confirm":
            return False, f"Multi-leg split must have status split_party_confirm, got {suggestion.suggestion_status}."
        lead_legs = [leg for leg in suggestion.legs if leg.includes_lead_passenger]
        if not lead_legs:
            return False, "Split suggestion must mark one leg with includes_lead_passenger=true."
        if len(lead_legs) > 1:
            return False, "Split suggestion must mark exactly one leg with includes_lead_passenger=true."
        lead_leg = lead_legs[0]
        lead_flight = by_no[lead_leg.flight_no]
        if lead_leg.passengers_assigned > lead_flight.open_seats_adjacent_max:
            return False, (
                f"Lead leg {lead_leg.flight_no} assigns {lead_leg.passengers_assigned} passengers "
                f"but only {lead_flight.open_seats_adjacent_max} adjacent seats are available."
            )
        max_leg_pax = max(leg.passengers_assigned for leg in suggestion.legs)
        if lead_leg.passengers_assigned < max_leg_pax:
            return False, (
                f"Lead passenger must travel with the largest split group ({max_leg_pax} pax), "
                f"not on the {lead_leg.passengers_assigned}-pax leg ({lead_leg.flight_no})."
            )
        best_possible_lead = max(
            min(booking.party_size - 1, f.open_seats_adjacent_max, f.open_seats_total)
            for f in candidates
        )
        if lead_leg.passengers_assigned < best_possible_lead:
            return False, (
                f"Lead leg {lead_leg.flight_no} seats only {lead_leg.passengers_assigned} pax, "
                f"but a valid flight can seat {best_possible_lead} together."
            )

        # Reject split when a closer valid flight of equal or better status/weather exists
        lead_dt = parse_dt(lead_flight.departure_datetime)
        for sec_leg in suggestion.legs:
            if sec_leg.flight_no == lead_leg.flight_no:
                continue
            sec_flight = by_no[sec_leg.flight_no]
            chosen_gap = abs((parse_dt(sec_flight.departure_datetime) - lead_dt).total_seconds())
            sec_quality = (sec_flight.flight_status == "delayed", sec_flight.weather_risk_flag)
            sec_keeps_adj = sec_flight.open_seats_adjacent_max >= sec_leg.passengers_assigned

            closer_alt: Optional[tuple[float, FlightAvailability]] = None
            for alt in candidates:
                if alt.flight_no in seen:
                    continue
                if alt.open_seats_total < sec_leg.passengers_assigned:
                    continue
                if sec_leg.passengers_assigned > 1 and sec_keeps_adj and alt.open_seats_adjacent_max < sec_leg.passengers_assigned:
                    continue
                alt_quality = (alt.flight_status == "delayed", alt.weather_risk_flag)
                if alt_quality > sec_quality:
                    continue
                alt_gap = abs((parse_dt(alt.departure_datetime) - lead_dt).total_seconds())
                if alt_gap < chosen_gap:
                    if closer_alt is None or alt_gap < closer_alt[0]:
                        closer_alt = (alt_gap, alt)

            if closer_alt is not None:
                alt_gap, alt = closer_alt
                return False, (
                    f"Split leg {sec_leg.flight_no} departs {_format_gap(chosen_gap)} from lead flight "
                    f"{lead_leg.flight_no}, but closer valid flight {alt.flight_no} departs "
                    f"{_format_gap(alt_gap)} away."
                )

    return True, None
