import json
from types import SimpleNamespace
from fastapi.testclient import TestClient
import app.llm as llm_mod
import app.main as main_mod
from app.models import Booking, ConfirmationRecord, FlightAvailability
from app.rules import build_deterministic_suggestion

client = TestClient(main_mod.app)


def _sample_booking(**overrides) -> Booking:
    data = dict(
        booking_id="BKG-10011",
        party_size=4,
        lead_passenger_name="C. Mbeki",
        cancelled_flight_no="WN3055",
        origin_airport="DEN",
        destination_airport="LAX",
        scheduled_departure="2026-11-16T10:45:00",
        cancellation_time="2026-11-16T06:50:00",
        fare_class="Wanna Get Away",
        fare_paid_usd=1248.0,
        waiver_eligible=True,
        earliest_acceptable_departure="2026-11-18T09:00:00",
    )
    data.update(overrides)
    return Booking(**data)


def _sample_flights() -> list[FlightAvailability]:
    return [
        FlightAvailability(
            flight_no="WN1088",
            origin_airport="DEN",
            destination_airport="LAX",
            departure_datetime="2026-11-20T07:50",
            arrival_datetime="2026-11-20T09:20",
            aircraft_type="737 MAX 8",
            open_seats_total=15,
            open_seats_adjacent_max=3,
            fare_class_open="Wanna Get Away",
            base_fare_usd=154.0,
            flight_status="scheduled",
            weather_risk_flag=False,
        ),
        FlightAvailability(
            flight_no="WN1097",
            origin_airport="DEN",
            destination_airport="LAX",
            departure_datetime="2026-11-20T13:45",
            arrival_datetime="2026-11-20T15:15",
            aircraft_type="737 MAX 8",
            open_seats_total=4,
            open_seats_adjacent_max=2,
            fare_class_open="Wanna Get Away Plus",
            base_fare_usd=233.0,
            flight_status="scheduled",
            weather_risk_flag=False,
        ),
    ]


def test_waiting_generates_fallback_when_suggestion_missing(monkeypatch) -> None:
    b = _sample_booking()
    monkeypatch.setattr(main_mod, "fetch_all_bookings", lambda: [b])
    monkeypatch.setattr(main_mod, "fetch_confirmation_status_map", lambda: {})
    monkeypatch.setattr(main_mod, "fetch_latest_suggestions_map", lambda: {})
    monkeypatch.setattr(main_mod, "fetch_all_flights", _sample_flights)

    res = client.get("/rebookings/waiting")
    assert res.status_code == 200
    body = res.json()
    assert body["total_waiting"] == 1
    assert body["items"][0]["suggestion"]["suggestion_status"] == "split_party_confirm"


def test_confirm_returns_409_when_already_confirmed(monkeypatch) -> None:
    b = _sample_booking()
    monkeypatch.setattr(main_mod, "fetch_booking", lambda _bid: b)
    monkeypatch.setattr(
        main_mod,
        "fetch_confirmation_for_booking",
        lambda _bid: {"booking_id": b.booking_id, "suggestion_status": "split_party_confirm"},
    )

    res = client.post("/rebookings/BKG-10011/confirm", json={"confirmed_by": "A. Agent"})
    assert res.status_code == 409


def test_confirm_rejects_suggestion_from_another_booking(monkeypatch) -> None:
    b = _sample_booking()
    monkeypatch.setattr(main_mod, "fetch_booking", lambda _bid: b)
    monkeypatch.setattr(main_mod, "fetch_confirmation_for_booking", lambda _bid: None)
    monkeypatch.setattr(
        main_mod,
        "fetch_suggestion_by_id",
        lambda _sid: {"id": "sug-other", "booking_id": "BKG-99999", "suggestion_json": {}},
    )

    res = client.post(
        "/rebookings/BKG-10011/confirm",
        json={"confirmed_by": "A. Agent", "suggestion_id": "sug-other"},
    )
    assert res.status_code == 400


def test_confirm_rejects_no_option_found_and_route_rm_keeps_waiting(monkeypatch) -> None:
    b = _sample_booking(booking_id="BKG-10035", party_size=3, origin_airport="PHX", destination_airport="DEN")
    no_opt = build_deterministic_suggestion(b, [])
    no_opt.suggestion_id = "sug-35"

    monkeypatch.setattr(main_mod, "fetch_booking", lambda _bid: b)
    monkeypatch.setattr(main_mod, "fetch_confirmation_for_booking", lambda _bid: None)
    monkeypatch.setattr(main_mod, "fetch_latest_suggestions_map", lambda: {"BKG-10035": no_opt})

    res = client.post("/rebookings/BKG-10035/confirm", json={"confirmed_by": "A. Agent"})
    assert res.status_code == 400

    monkeypatch.setattr(
        main_mod,
        "record_confirmation",
        lambda booking, suggestion, confirmed_by, notes=None, suggestion_id=None: ConfirmationRecord(
            id="conf-1",
            booking_id=booking.booking_id,
            suggestion_id=suggestion_id,
            suggestion_status="no_option_found",
            confirmed_by=confirmed_by,
            legs_json=[],
            notes=notes,
            confirmed_at="2026-12-23T18:00:00Z",
        ),
    )
    rm_res = client.post("/rebookings/BKG-10035/route-rm", json={"routed_by": "J. Agent"})
    assert rm_res.status_code == 200
    assert rm_res.json()["confirmed_by"] == "J. Agent"

    monkeypatch.setattr(main_mod, "fetch_all_bookings", lambda: [b])
    monkeypatch.setattr(
        main_mod,
        "fetch_confirmation_status_map",
        lambda: {"BKG-10035": {"suggestion_status": "no_option_found", "confirmed_by": "J. Agent"}},
    )
    waiting = client.get("/rebookings/waiting").json()
    assert waiting["total_waiting"] == 1
    assert waiting["total_confirmed"] == 0
    assert waiting["items"][0]["routed_to_rm"] is True
    assert waiting["items"][0]["routed_by"] == "J. Agent"


def test_llm_fallback_when_model_returns_no_option_despite_valid_split(monkeypatch) -> None:
    b = _sample_booking()
    flights = _sample_flights()
    fake_none = build_deterministic_suggestion(b, []).model_dump()

    class FakeCompletions:
        @staticmethod
        def create(**_kwargs):
            msg = SimpleNamespace(content=json.dumps(fake_none))
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    class FakeOpenAI:
        def __init__(self, **_kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(llm_mod, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        llm_mod,
        "get_settings",
        lambda: SimpleNamespace(
            openrouter_api_key="test-key",
            openrouter_base_url="https://example.invalid/v1",
            openrouter_model="test/model",
        ),
    )

    suggestion, model_name = llm_mod.generate_llm_suggestion(b, flights, flights)
    assert suggestion.suggestion_status == "split_party_confirm"
    assert "rules-guardrail" in model_name
    assert any("LLM_GUARDRAIL_OVERRIDE" in flag for flag in suggestion.flags)


def test_llm_merges_infant_delay_and_onward_flags_even_when_model_omits_them(monkeypatch) -> None:
    b = _sample_booking(
        booking_id="BKG-FLAG-MERGE",
        party_size=1,
        travels_with_infant=True,
        onward_connection_flight_no="WN2000",
    )
    leg_flight = FlightAvailability(
        flight_no="WN1088",
        origin_airport="DEN",
        destination_airport="LAX",
        departure_datetime="2026-11-20T07:50",
        arrival_datetime="2026-11-20T09:20",
        aircraft_type="737 MAX 8",
        open_seats_total=15,
        open_seats_adjacent_max=3,
        fare_class_open="Wanna Get Away",
        base_fare_usd=154.0,
        flight_status="delayed",
        weather_risk_flag=True,
    )
    onward = FlightAvailability(
        flight_no="WN2000",
        origin_airport="LAX",
        destination_airport="SFO",
        departure_datetime="2026-11-20T09:45",
        arrival_datetime="2026-11-20T11:00",
        aircraft_type="737-700",
        open_seats_total=5,
        open_seats_adjacent_max=2,
        fare_class_open="Anytime",
        base_fare_usd=180.0,
        flight_status="scheduled",
        weather_risk_flag=False,
    )
    model_payload = build_deterministic_suggestion(b, [leg_flight]).model_dump()
    model_payload["flags"] = []  # simulate LLM dropping all safety flags

    class FakeCompletions:
        @staticmethod
        def create(**_kwargs):
            msg = SimpleNamespace(content=json.dumps(model_payload))
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    class FakeOpenAI:
        def __init__(self, **_kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(llm_mod, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        llm_mod,
        "get_settings",
        lambda: SimpleNamespace(
            openrouter_api_key="test-key",
            openrouter_base_url="https://example.invalid/v1",
            openrouter_model="test/model",
        ),
    )

    suggestion, model_name = llm_mod.generate_llm_suggestion(
        b, [leg_flight], [leg_flight], all_flights=[leg_flight, onward]
    )
    assert model_name == "test/model"
    assert any("TRAVELS_WITH_INFANT" in flag for flag in suggestion.flags)
    assert any("DELAYED_FLIGHT" in flag for flag in suggestion.flags)
    assert any("ONWARD_CONNECTION_MISSED" in flag for flag in suggestion.flags)


def test_confirm_fallback_checks_onward_connection(monkeypatch) -> None:
    b = _sample_booking(
        booking_id="BKG-CONF-ONWARD",
        party_size=1,
        onward_connection_flight_no="WN2000",
    )
    leg_flight = FlightAvailability(
        flight_no="WN1088",
        origin_airport="DEN",
        destination_airport="LAX",
        departure_datetime="2026-11-20T07:50",
        arrival_datetime="2026-11-20T09:20",
        aircraft_type="737 MAX 8",
        open_seats_total=15,
        open_seats_adjacent_max=3,
        fare_class_open="Wanna Get Away",
        base_fare_usd=154.0,
        flight_status="scheduled",
        weather_risk_flag=False,
    )
    onward = FlightAvailability(
        flight_no="WN2000",
        origin_airport="LAX",
        destination_airport="SFO",
        departure_datetime="2026-11-20T09:40",
        arrival_datetime="2026-11-20T11:00",
        aircraft_type="737-700",
        open_seats_total=5,
        open_seats_adjacent_max=2,
        fare_class_open="Anytime",
        base_fare_usd=180.0,
        flight_status="scheduled",
        weather_risk_flag=False,
    )
    saved = {}

    monkeypatch.setattr(main_mod, "fetch_booking", lambda _bid: b)
    monkeypatch.setattr(main_mod, "fetch_confirmation_for_booking", lambda _bid: None)
    monkeypatch.setattr(main_mod, "fetch_latest_suggestions_map", lambda: {})
    monkeypatch.setattr(main_mod, "fetch_all_flights", lambda: [leg_flight, onward])
    monkeypatch.setattr(
        main_mod,
        "save_suggestion",
        lambda _model, sug: (saved.setdefault("flags", sug.flags), sug)[1],
    )
    monkeypatch.setattr(
        main_mod,
        "record_confirmation",
        lambda booking, suggestion, confirmed_by, notes=None, suggestion_id=None: ConfirmationRecord(
            id="conf-2",
            booking_id=booking.booking_id,
            suggestion_id=suggestion_id,
            suggestion_status=suggestion.suggestion_status,
            confirmed_by=confirmed_by,
            legs_json=[leg.model_dump() for leg in suggestion.legs],
            confirmed_at="2026-12-23T19:00:00Z",
        ),
    )

    res = client.post("/rebookings/BKG-CONF-ONWARD/confirm", json={"confirmed_by": "A. Agent"})
    assert res.status_code == 200
    assert any("ONWARD_CONNECTION_MISSED" in flag for flag in saved["flags"])
