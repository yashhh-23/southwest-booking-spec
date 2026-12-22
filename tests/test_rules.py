from app.models import Booking, FlightAvailability
from app.rules import build_deterministic_suggestion, filter_candidate_flights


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


def test_t1_eligible_single_booking() -> None:
    s = build_deterministic_suggestion(_booking(), [_flight()])
    assert s.status == "proposed"
    assert s.requires_agent_confirmation is True
    assert s.pricing.fare_paid_usd == 200.00
    assert s.pricing.fare_difference_usd == 0.0
    assert s.pricing.change_fee_usd == 0.0
    assert s.legs[0].documentation_line == "STORM WAIVER DEN NOV26 - WN3001"


def test_t2_non_covered_anytime_booking() -> None:
    b = _booking(fare_class="Anytime", waiver_eligible=False)
    s = build_deterministic_suggestion(b, [_flight()])
    assert s.status == "proposed"
    assert s.legs[0].documentation_line is None
    assert s.pricing.fare_difference_usd is None
    assert "R10" in s.rules_cited and "R13" in s.rules_cited


def test_t3_eligible_family_of_four_split_party() -> None:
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
            flight_no="WN1027",
            destination_airport="MCO",
            departure_datetime="2026-11-18T17:45",
            arrival_datetime="2026-11-18T23:40",
            open_seats_total=3,
            open_seats_adjacent_max=1,
            flight_status="delayed",
            weather_risk_flag=True,
        ),
        _flight(
            flight_no="WN1052",
            destination_airport="MCO",
            departure_datetime="2026-11-19T09:00",
            arrival_datetime="2026-11-19T14:55",
            open_seats_total=2,
            open_seats_adjacent_max=1,
            flight_status="delayed",
            weather_risk_flag=True,
        ),
    ]
    s = build_deterministic_suggestion(b, flights)
    assert s.status == "proposed"
    assert s.is_split is True
    assert [leg.passengers_assigned for leg in s.legs] == [3, 1]
    assert sum(leg.passengers_assigned for leg in s.legs) == 4
    assert all(leg.documentation_line == "STORM WAIVER DEN NOV26 - WN3030" for leg in s.legs)
    assert all(leg.delayed_flag is True for leg in s.legs)
    assert s.pricing.fare_difference_usd == 0.0
    assert s.pricing.change_fee_usd == 0.0


def test_family_of_four_only_three_adjacent_seats() -> None:
    b = _booking(
        booking_id="BKG-10050",
        party_size=4,
        cancelled_flight_no="WN3041",
        destination_airport="PHX",
        fare_paid_usd=1056.80,
        earliest_acceptable_departure="2026-11-18T08:30:00",
        agent_note="Party of 4 must sit together.",
    )
    f = _flight(open_seats_total=7, open_seats_adjacent_max=3)
    s = build_deterministic_suggestion(b, [f])
    assert s.status == "proposed"
    assert s.is_split is False
    assert any("ADJACENCY_LIMIT" in flag for flag in s.flags)
    assert "do not promise seat moves" in s.legs[0].seating_note.lower()


def test_t4_out_of_scope_nov_24_routes_to_rm() -> None:
    s = build_deterministic_suggestion(_booking(), [_flight()], requested_departure_date="2026-11-24")
    assert s.status == "out_of_scope"
    assert s.route_to_revenue_management is True
    assert s.legs == []


def test_t5_cancelled_flight_excluded() -> None:
    cancelled = _flight(flight_no="WN1025", flight_status="cancelled", open_seats_total=10, open_seats_adjacent_max=4)
    assert filter_candidate_flights(_booking(), [cancelled]) == []
