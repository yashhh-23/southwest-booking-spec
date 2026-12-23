from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Optional
import httpx
from app.config import get_settings
from app.models import (
    Booking,
    ConfirmationRecord,
    FlightAvailability,
    RebookingSuggestion,
)


@lru_cache
def _client() -> httpx.Client:
    return httpx.Client(timeout=20.0)


def _headers(extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    settings = get_settings()
    base = {
        "apikey": settings.supabase_key,
        "Authorization": f"Bearer {settings.supabase_key}",
        "Content-Type": "application/json",
    }
    if extra:
        base.update(extra)
    return base


def _url(table: str) -> str:
    settings = get_settings()
    return f"{settings.supabase_url.rstrip('/')}/rest/v1/{table}"


def _get(table: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
    res = _client().get(_url(table), headers=_headers(), params=params)
    res.raise_for_status()
    return res.json()


def _insert(table: str, payload: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    res = _client().post(
        _url(table),
        headers=_headers({"Prefer": "return=representation"}),
        json=payload,
    )
    res.raise_for_status()
    return res.json()


def upsert_rows(table: str, rows: list[dict[str, Any]], on_conflict: str) -> list[dict[str, Any]]:
    if not rows:
        return []
    res = _client().post(
        _url(table),
        headers=_headers({"Prefer": "resolution=merge-duplicates,return=representation"}),
        params={"on_conflict": on_conflict},
        json=rows,
    )
    res.raise_for_status()
    return res.json()


def fetch_booking(booking_id: str) -> Optional[Booking]:
    rows = _get("cancelled_bookings", {"booking_id": f"eq.{booking_id}", "limit": "1"})
    if not rows:
        return None
    return Booking.model_validate(rows[0])


def fetch_all_bookings() -> list[Booking]:
    rows = _get("cancelled_bookings", {"select": "*", "order": "cancellation_time.desc"})
    return [Booking.model_validate(row) for row in rows]


def fetch_all_flights() -> list[FlightAvailability]:
    rows = _get("flight_availability", {"select": "*"})
    return [FlightAvailability.model_validate(row) for row in rows]


def fetch_flights_for_route(origin: str, destination: str) -> list[FlightAvailability]:
    rows = _get(
        "flight_availability",
        {
            "select": "*",
            "origin_airport": f"eq.{origin.upper()}",
            "destination_airport": f"eq.{destination.upper()}",
        },
    )
    return [FlightAvailability.model_validate(row) for row in rows]


def save_suggestion(model_name: str, suggestion: RebookingSuggestion) -> RebookingSuggestion:
    inserted = _insert(
        "rebooking_suggestions",
        {
            "booking_id": suggestion.booking_id,
            "model_name": model_name,
            "suggestion_json": suggestion.model_dump(
                exclude={"suggestion_id", "model_name", "generated_at"}
            ),
            "requires_agent_confirmation": True,
        },
    )
    if inserted:
        suggestion.suggestion_id = inserted[0].get("id")
        suggestion.generated_at = inserted[0].get("created_at")
    suggestion.model_name = model_name
    return suggestion


def fetch_latest_suggestions_map() -> dict[str, RebookingSuggestion]:
    rows = _get("rebooking_suggestions", {"select": "*", "order": "created_at.desc"})
    latest: dict[str, RebookingSuggestion] = {}
    for row in rows:
        bid = row["booking_id"]
        if bid in latest:
            continue
        payload = dict(row.get("suggestion_json") or {})
        payload["booking_id"] = bid
        payload["suggestion_id"] = row.get("id")
        payload["model_name"] = row.get("model_name")
        payload["generated_at"] = row.get("created_at")
        payload["requires_agent_confirmation"] = True
        try:
            latest[bid] = RebookingSuggestion.model_validate(payload)
        except Exception:
            continue
    return latest


def fetch_suggestion_by_id(suggestion_id: str) -> Optional[dict[str, Any]]:
    rows = _get("rebooking_suggestions", {"id": f"eq.{suggestion_id}", "limit": "1"})
    return rows[0] if rows else None


def fetch_confirmation_for_booking(booking_id: str) -> Optional[dict[str, Any]]:
    rows = _get("rebooking_confirmations", {"booking_id": f"eq.{booking_id}", "limit": "1"})
    return rows[0] if rows else None


def fetch_confirmation_status_map() -> dict[str, dict[str, Any]]:
    rows = _get("rebooking_confirmations", {"select": "booking_id,suggestion_status,confirmed_by,notes"})
    return {row["booking_id"]: row for row in rows}


def fetch_confirmed_ids() -> set[str]:
    rows = _get("rebooking_confirmations", {"select": "booking_id"})
    return {
        row["booking_id"]
        for row in rows
        if row.get("suggestion_status") != "no_option_found"
    }


def fetch_confirmations() -> list[ConfirmationRecord]:
    rows = _get("rebooking_confirmations", {"select": "*", "order": "confirmed_at.desc"})
    if not rows:
        return []

    booking_map = {b.booking_id: b for b in fetch_all_bookings()}
    records: list[ConfirmationRecord] = []
    for row in rows:
        b = booking_map.get(row["booking_id"])
        records.append(
            ConfirmationRecord(
                id=row.get("id"),
                booking_id=row["booking_id"],
                suggestion_id=row.get("suggestion_id"),
                suggestion_status=row["suggestion_status"],
                confirmed_by=row.get("confirmed_by") or "unknown",
                legs_json=row.get("legs_json") or [],
                notes=row.get("notes"),
                confirmed_at=row.get("confirmed_at") or datetime.now(timezone.utc).isoformat(),
                lead_passenger_name=b.lead_passenger_name if b else None,
                party_size=b.party_size if b else None,
                origin_airport=b.origin_airport if b else None,
                destination_airport=b.destination_airport if b else None,
                waiver_eligible=b.waiver_eligible if b else None,
            )
        )
    return records


def record_confirmation(
    booking: Booking,
    suggestion: Optional[RebookingSuggestion],
    confirmed_by: str,
    notes: Optional[str] = None,
    suggestion_id: Optional[str] = None,
) -> ConfirmationRecord:
    status = suggestion.suggestion_status if suggestion else "no_option_found"
    legs_json = [leg.model_dump() for leg in suggestion.legs] if suggestion else []
    sid = suggestion_id or (suggestion.suggestion_id if suggestion else None)

    saved = _insert(
        "rebooking_confirmations",
        {
            "booking_id": booking.booking_id,
            "suggestion_id": sid,
            "suggestion_status": status,
            "confirmed_by": confirmed_by,
            "legs_json": legs_json,
            "notes": notes,
        },
    )
    row = saved[0] if saved else {}
    return ConfirmationRecord(
        id=row.get("id"),
        booking_id=booking.booking_id,
        suggestion_id=sid,
        suggestion_status=status,
        confirmed_by=confirmed_by,
        legs_json=legs_json,
        notes=notes,
        confirmed_at=row.get("confirmed_at") or datetime.now(timezone.utc).isoformat(),
        lead_passenger_name=booking.lead_passenger_name,
        party_size=booking.party_size,
        origin_airport=booking.origin_airport,
        destination_airport=booking.destination_airport,
        waiver_eligible=booking.waiver_eligible,
    )
