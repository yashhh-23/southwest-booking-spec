from fastapi import FastAPI, HTTPException
from app.db import fetch_booking, fetch_flights_for_route, save_suggestion
from app.llm import generate_llm_suggestion
from app.models import RebookingSuggestion, SuggestRequest
from app.rules import build_deterministic_suggestion, filter_candidate_flights, is_out_of_scope

app = FastAPI(
    title="Southwest Denver Storm Rebooking Suggestion Service",
    description="Prepares rule-grounded rebooking suggestions from Supabase using OpenRouter. Never confirms bookings or overrides waiver_eligible.",
    version="1.0.0",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/rebookings/{booking_id}/suggest", response_model=RebookingSuggestion)
def suggest_rebooking(booking_id: str, body: SuggestRequest | None = None) -> RebookingSuggestion:
    req = body or SuggestRequest()
    booking = fetch_booking(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail=f"Booking {booking_id} not found")

    oos = is_out_of_scope(
        booking,
        requested_departure_date=req.requested_departure_date,
        requested_origin_airport=req.requested_origin_airport,
        requested_destination_airport=req.requested_destination_airport,
    )
    if oos:
        suggestion = build_deterministic_suggestion(
            booking,
            [],
            requested_departure_date=req.requested_departure_date,
            requested_origin_airport=req.requested_origin_airport,
            requested_destination_airport=req.requested_destination_airport,
        )
        save_suggestion("rules-engine", suggestion)
        return suggestion

    flights = fetch_flights_for_route(booking.origin_airport, booking.destination_airport)
    candidates = filter_candidate_flights(booking, flights)

    if req.use_llm and candidates:
        suggestion, model_name = generate_llm_suggestion(booking, candidates)
    else:
        suggestion = build_deterministic_suggestion(booking, flights)
        model_name = "rules-engine"

    save_suggestion(model_name, suggestion)
    return suggestion
