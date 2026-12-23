from app.models import Booking, FlightAvailability
from app.rules import (
    build_deterministic_suggestion,
    filter_candidate_flights,
    validate_suggestion,
)


def _booking(**overrides) -> Booking:
    base = dict(
        booking_id="BKG-TEST",
        party_size=1,
        lead_passenger_name="T. Passenger",
        cancelled_flight_no="WN3001",
        origin_airport="DEN",
        destination_airport="PHX",
        scheduled_departure="2026-11-16T08:00:00",
        cancellation_time="2026-11-16T04:00:00",
        fare_class="Wanna Get Away",
        fare_paid_usd=200.00,
        waiver_eligible=True,
        earliest_acceptable_departure="2026-11-18T12:00:00",
    )
    base.update(overrides)
    return Booking(**base)


def _flight(**overrides) -> FlightAvailability:
    base = dict(
        flight_no="WN1028",
        origin_airport="DEN",
        destination_airport="PHX",
        departure_datetime="2026-11-18T18:20",
        arrival_datetime="2026-11-18T20:15",
        aircraft_type="737-700",
        open_seats_total=7,
        open_seats_adjacent_max=3,
        fare_class_open="Wanna Get Away",
        base_fare_usd=158.00,
        flight_status="scheduled",
        weather_risk_flag=False,
    )
    base.update(overrides)
    return FlightAvailability(**base)


def test_t1_eligible_single_booking_ready_to_confirm() -> None:
    s = build_deterministic_suggestion(_booking(), [_flight()])
    assert s.suggestion_status == "ready_to_confirm"
    assert s.requires_agent_confirmation is True
    assert s.pricing.fare_paid_usd == 200.00
    assert s.pricing.fare_difference_usd == 0.0
    assert s.pricing.change_fee_usd == 0.0
    assert s.legs[0].documentation_line == "STORM WAIVER DEN NOV26 - WN3001"
    assert s.legs[0].includes_lead_passenger is True


def test_t2_non_covered_anytime_booking() -> None:
    b = _booking(fare_class="Anytime", waiver_eligible=False)
    s = build_deterministic_suggestion(b, [_flight()])
    assert s.suggestion_status == "ready_to_confirm"
    assert s.legs[0].documentation_line is None
    assert s.pricing.fare_difference_usd is None
    assert "R10" in s.rules_cited and "R13" in s.rules_cited


def test_t3_family_of_four_when_best_flight_has_three_adjacent_must_split() -> None:
    """Acceptance criteria: party_size=4 whose best flight has open_seats_adjacent_max=3
    MUST return split_party_confirm with 3 (incl. lead) on that flight and 1 on another valid flight.
    NEVER put all 4 on the 3-adjacent flight!"""
    b = _booking(
        booking_id="BKG-10011",
        party_size=4,
        lead_passenger_name="C. Mbeki",
        cancelled_flight_no="WN3055",
        destination_airport="LAX",
        fare_paid_usd=1248.00,
        earliest_acceptable_departure="2026-11-18T09:00:00",
        agent_note="Party of 4 must sit together.",
    )
    flights = [
        _flight(
            flight_no="WN1088",
            destination_airport="LAX",
            departure_datetime="2026-11-20T07:50",
            arrival_datetime="2026-11-20T09:20",
            open_seats_total=15,
            open_seats_adjacent_max=3,
            flight_status="scheduled",
            weather_risk_flag=False,
        ),
        _flight(
            flight_no="WN1097",
            destination_airport="LAX",
            departure_datetime="2026-11-20T13:45",
            arrival_datetime="2026-11-20T15:15",
            open_seats_total=4,
            open_seats_adjacent_max=2,
            flight_status="scheduled",
            weather_risk_flag=False,
        ),
    ]
    s = build_deterministic_suggestion(b, flights)
    assert s.suggestion_status == "split_party_confirm"
    assert s.is_split is True
    assert s.requires_agent_confirmation is True
    assert len(s.legs) == 2

    lead_leg, second_leg = s.legs
    assert lead_leg.flight_no == "WN1088"
    assert lead_leg.passengers_assigned == 3
    assert lead_leg.includes_lead_passenger is True
    assert lead_leg.open_seats_adjacent_max == 3
    assert second_leg.flight_no == "WN1097"
    assert second_leg.passengers_assigned == 1
    assert second_leg.includes_lead_passenger is False
    assert sum(leg.passengers_assigned for leg in s.legs) == 4
    assert all(leg.documentation_line == "STORM WAIVER DEN NOV26 - WN3055" for leg in s.legs)


def test_t3_family_of_four_no_three_adjacent_still_splits_safely() -> None:
    b = _booking(
        booking_id="BKG-10003",
        party_size=4,
        cancelled_flight_no="WN3030",
        destination_airport="MCO",
        fare_paid_usd=1096.80,
        earliest_acceptable_departure="2026-11-18T08:00:00",
        agent_note="Party of 4 must sit together.",
    )
    flights = [
        _flight(
            flight_no="WN1092",
            destination_airport="MCO",
            departure_datetime="2026-11-20T09:00",
            arrival_datetime="2026-11-20T14:55",
            open_seats_total=4,
            open_seats_adjacent_max=2,
            flight_status="scheduled",
            weather_risk_flag=True,
        ),
        _flight(
            flight_no="WN1132",
            destination_airport="MCO",
            departure_datetime="2026-11-21T09:00",
            arrival_datetime="2026-11-21T14:55",
            open_seats_total=3,
            open_seats_adjacent_max=2,
            flight_status="scheduled",
            weather_risk_flag=True,
        ),
    ]
    s = build_deterministic_suggestion(b, flights)
    assert s.suggestion_status == "split_party_confirm"
    assert s.is_split is True
    assert [leg.passengers_assigned for leg in s.legs] == [2, 2]
    assert s.legs[0].includes_lead_passenger is True
    assert all(leg.documentation_line == "STORM WAIVER DEN NOV26 - WN3030" for leg in s.legs)


def test_validator_rejects_putting_four_on_three_adjacent_flight() -> None:
    b = _booking(party_size=4, destination_airport="LAX")
    f = _flight(flight_no="WN1088", destination_airport="LAX", open_seats_total=15, open_seats_adjacent_max=3)
    bad = build_deterministic_suggestion(_booking(party_size=1, destination_airport="LAX"), [f])
    bad.booking_id = b.booking_id
    bad.party_size = 4
    bad.legs[0].passengers_assigned = 4
    ok, reason = validate_suggestion(b, [f], bad)
    assert ok is False
    assert "adjacent" in (reason or "").lower()


def test_t4_out_of_scope_nov_24_returns_no_option_and_routes_to_rm() -> None:
    s = build_deterministic_suggestion(_booking(), [_flight()], requested_departure_date="2026-11-24")
    assert s.suggestion_status == "no_option_found"
    assert s.route_to_revenue_management is True
    assert s.legs == []


def test_t5_cancelled_flight_excluded() -> None:
    cancelled = _flight(flight_no="WN1025", flight_status="cancelled", open_seats_total=10, open_seats_adjacent_max=4)
    assert filter_candidate_flights(_booking(), [cancelled]) == []


def test_no_option_found_when_no_flights_meet_earliest_departure() -> None:
    b = _booking(earliest_acceptable_departure="2026-11-21T20:00:00")
    early = _flight(departure_datetime="2026-11-18T18:20", open_seats_total=7, open_seats_adjacent_max=3)
    s = build_deterministic_suggestion(b, [early])
    assert s.suggestion_status == "no_option_found"
    assert s.legs == []
    assert "no flight" in s.rationale.lower()


def test_non_covered_split_never_gets_doc_line() -> None:
    b = _booking(party_size=4, waiver_eligible=False, fare_class="Anytime", destination_airport="LAX")
    flights = [
        _flight(flight_no="WN1088", destination_airport="LAX", departure_datetime="2026-11-20T07:50", open_seats_total=15, open_seats_adjacent_max=3),
        _flight(flight_no="WN1097", destination_airport="LAX", departure_datetime="2026-11-20T13:45", open_seats_total=4, open_seats_adjacent_max=2),
    ]
    s = build_deterministic_suggestion(b, flights)
    assert s.suggestion_status == "split_party_confirm"
    assert all(leg.documentation_line is None for leg in s.legs)
    assert s.pricing.fare_difference_usd is None


def test_validator_rejects_lead_leg_exceeding_adjacent_max() -> None:
    b = _booking(party_size=4, destination_airport="LAX")
    f1 = _flight(flight_no="WN1017", destination_airport="LAX", departure_datetime="2026-11-18T13:45", open_seats_total=3, open_seats_adjacent_max=2)
    f2 = _flight(flight_no="WN1097", destination_airport="LAX", departure_datetime="2026-11-20T13:45", open_seats_total=4, open_seats_adjacent_max=2)
    bad = build_deterministic_suggestion(b, [f1, f2])
    # Force 3 on f1 (which only has 2 adjacent!) and 1 on f2
    bad.legs[0].flight_no = "WN1017"
    bad.legs[0].passengers_assigned = 3
    bad.legs[0].includes_lead_passenger = True
    bad.legs[1].flight_no = "WN1097"
    bad.legs[1].passengers_assigned = 1
    bad.legs[1].includes_lead_passenger = False
    ok, reason = validate_suggestion(b, [f1, f2], bad)
    assert ok is False
    assert "adjacent" in (reason or "").lower()


def test_validator_rejects_no_option_found_when_valid_split_exists() -> None:
    b = _booking(party_size=4, destination_airport="LAX")
    f1 = _flight(flight_no="WN1088", destination_airport="LAX", departure_datetime="2026-11-20T07:50", open_seats_total=15, open_seats_adjacent_max=3)
    f2 = _flight(flight_no="WN1097", destination_airport="LAX", departure_datetime="2026-11-20T13:45", open_seats_total=4, open_seats_adjacent_max=2)
    fake_none = build_deterministic_suggestion(b, [])
    ok, reason = validate_suggestion(b, [f1, f2], fake_none)
    assert ok is False
    assert "valid option exists" in (reason or "").lower()


def test_validator_does_not_mutate_missing_lead_flag() -> None:
    b = _booking(party_size=4, destination_airport="LAX")
    f1 = _flight(flight_no="WN1088", destination_airport="LAX", departure_datetime="2026-11-20T07:50", open_seats_total=15, open_seats_adjacent_max=3)
    f2 = _flight(flight_no="WN1097", destination_airport="LAX", departure_datetime="2026-11-20T13:45", open_seats_total=4, open_seats_adjacent_max=2)
    s = build_deterministic_suggestion(b, [f1, f2])
    for leg in s.legs:
        leg.includes_lead_passenger = False
    ok, reason = validate_suggestion(b, [f1, f2], s)
    assert ok is False
    assert "includes_lead_passenger" in (reason or "")
    assert all(leg.includes_lead_passenger is False for leg in s.legs)


def test_onward_connection_flagged_unverified() -> None:
    b = _booking(onward_connection_flight_no="WN3101")
    s = build_deterministic_suggestion(b, [_flight()])
    assert any("ONWARD_CONNECTION_UNVERIFIED" in flag for flag in s.flags)


def test_onward_connection_missed_when_buffer_under_45_minutes() -> None:
    b = _booking(onward_connection_flight_no="WN2000")
    leg = _flight(departure_datetime="2026-11-18T18:20", arrival_datetime="2026-11-18T20:15")
    onward = _flight(
        flight_no="WN2000",
        origin_airport="PHX",
        destination_airport="SAN",
        departure_datetime="2026-11-18T20:40",
        arrival_datetime="2026-11-18T21:55",
    )
    s = build_deterministic_suggestion(b, [leg], all_flights=[leg, onward])
    assert any("ONWARD_CONNECTION_MISSED" in flag for flag in s.flags)


def test_on_time_flight_beats_earlier_delayed_flight() -> None:
    b = _booking(earliest_acceptable_departure="2026-11-18T08:00:00")
    delayed = _flight(
        flight_no="WN1002",
        departure_datetime="2026-11-18T09:00",
        flight_status="delayed",
        open_seats_total=4,
        open_seats_adjacent_max=4,
    )
    ontime = _flight(
        flight_no="WN1004",
        departure_datetime="2026-11-18T13:00",
        flight_status="scheduled",
        open_seats_total=4,
        open_seats_adjacent_max=4,
    )
    s = build_deterministic_suggestion(b, [delayed, ontime])
    assert s.legs[0].flight_no == "WN1004"
    assert "on-time" in s.rationale.lower()


def test_delayed_only_option_rationale_warns_explicitly() -> None:
    b = _booking(earliest_acceptable_departure="2026-11-18T08:00:00")
    delayed = _flight(
        flight_no="WN1111",
        departure_datetime="2026-11-20T17:10",
        flight_status="delayed",
        open_seats_total=3,
        open_seats_adjacent_max=3,
    )
    s = build_deterministic_suggestion(b, [delayed])
    assert s.legs[0].flight_no == "WN1111"
    assert "delayed" in s.rationale.lower()
    assert "no on-time flight" in s.rationale.lower()


def test_infant_flag_explains_open_policy() -> None:
    b = _booking(travels_with_infant=True)
    s = build_deterministic_suggestion(b, [_flight()])
    assert any("lap infant" in flag.lower() for flag in s.flags)


def _bkg_10011_and_lax_flights() -> tuple[Booking, list[FlightAvailability]]:
    b = _booking(
        booking_id="BKG-10011",
        party_size=4,
        lead_passenger_name="C. Mbeki",
        cancelled_flight_no="WN3055",
        origin_airport="DEN",
        destination_airport="LAX",
        fare_paid_usd=1248.00,
        earliest_acceptable_departure="2026-11-18T09:00:00",
        agent_note="Party of 4 must sit together.",
    )
    flights = [
        _flight(
            flight_no="WN1017",
            origin_airport="DEN",
            destination_airport="LAX",
            departure_datetime="2026-11-18T13:45",
            arrival_datetime="2026-11-18T15:15",
            open_seats_total=3,
            open_seats_adjacent_max=2,
            flight_status="scheduled",
            weather_risk_flag=False,
        ),
        _flight(
            flight_no="WN1088",
            origin_airport="DEN",
            destination_airport="LAX",
            departure_datetime="2026-11-20T07:50",
            arrival_datetime="2026-11-20T09:20",
            open_seats_total=15,
            open_seats_adjacent_max=3,
            flight_status="scheduled",
            weather_risk_flag=False,
        ),
        _flight(
            flight_no="WN1097",
            origin_airport="DEN",
            destination_airport="LAX",
            departure_datetime="2026-11-20T13:45",
            arrival_datetime="2026-11-20T15:15",
            open_seats_total=4,
            open_seats_adjacent_max=2,
            flight_status="scheduled",
            weather_risk_flag=False,
        ),
    ]
    return b, flights


def test_bkg_10011_split_picks_closest_wn1097_over_wn1017() -> None:
    b, flights = _bkg_10011_and_lax_flights()
    s = build_deterministic_suggestion(b, flights)
    assert s.suggestion_status == "split_party_confirm"
    assert [(leg.flight_no, leg.passengers_assigned, leg.includes_lead_passenger) for leg in s.legs] == [
        ("WN1088", 3, True),
        ("WN1097", 1, False),
    ]


def test_validator_rejects_wn1017_when_closer_wn1097_exists() -> None:
    b, flights = _bkg_10011_and_lax_flights()
    wn1088 = next(f for f in flights if f.flight_no == "WN1088")
    wn1017 = next(f for f in flights if f.flight_no == "WN1017")
    far_split = build_deterministic_suggestion(b, [wn1088, wn1017])
    assert [leg.flight_no for leg in far_split.legs] == ["WN1088", "WN1017"]

    ok, reason = validate_suggestion(b, flights, far_split)
    assert ok is False
    assert "WN1097" in (reason or "")
    assert "WN1017" in (reason or "")


def test_validator_accepts_wn1088_and_wn1097_closest_split() -> None:
    b, flights = _bkg_10011_and_lax_flights()
    s = build_deterministic_suggestion(b, flights)
    ok, reason = validate_suggestion(b, flights, s)
    assert ok is True
    assert reason is None


def test_validator_does_not_force_closer_delayed_flight() -> None:
    b, flights = _bkg_10011_and_lax_flights()
    wn1088 = next(f for f in flights if f.flight_no == "WN1088")
    wn1097 = next(f for f in flights if f.flight_no == "WN1097")
    closer_delayed = _flight(
        flight_no="WN1089",
        origin_airport="DEN",
        destination_airport="LAX",
        departure_datetime="2026-11-20T09:00",
        arrival_datetime="2026-11-20T10:30",
        open_seats_total=4,
        open_seats_adjacent_max=2,
        flight_status="delayed",
        weather_risk_flag=False,
    )
    chosen = build_deterministic_suggestion(b, [wn1088, wn1097])
    ok, reason = validate_suggestion(b, [wn1088, wn1097, closer_delayed], chosen)
    assert ok is True
    assert reason is None


def test_validator_rejects_lead_passenger_on_smaller_split_leg() -> None:
    b, flights = _bkg_10011_and_lax_flights()
    bad = build_deterministic_suggestion(b, flights)
    # Flip includes_lead_passenger onto the 1-pax leg (simulating LLM bug)
    bad.legs[0].includes_lead_passenger = False
    bad.legs[1].includes_lead_passenger = True
    ok, reason = validate_suggestion(b, flights, bad)
    assert ok is False
    assert "largest split group" in (reason or "").lower()
