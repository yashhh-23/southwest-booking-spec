from functools import lru_cache
from supabase import create_client, Client
from app.config import get_settings
from app.models import Booking, FlightAvailability, RebookingSuggestion


@lru_cache
def get_supabase() -> Client:
    settings = get_settings()
    return create_client(settings.supabase_url, settings.supabase_key)


def fetch_booking(booking_id: str) -> Booking | None:
    res = (
        get_supabase()
        .table("cancelled_bookings")
        .select("*")
        .eq("booking_id", booking_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        return None
    return Booking.model_validate(res.data[0])


def fetch_flights_for_route(origin: str, destination: str) -> list[FlightAvailability]:
    res = (
        get_supabase()
        .table("flight_availability")
        .select("*")
        .eq("origin_airport", origin.upper())
        .eq("destination_airport", destination.upper())
        .execute()
    )
    return [FlightAvailability.model_validate(row) for row in (res.data or [])]


def save_suggestion(model_name: str, suggestion: RebookingSuggestion) -> None:
    get_supabase().table("rebooking_suggestions").insert(
        {
            "booking_id": suggestion.booking_id,
            "model_name": model_name,
            "suggestion_json": suggestion.model_dump(),
            "requires_agent_confirmation": True,
        }
    ).execute()
