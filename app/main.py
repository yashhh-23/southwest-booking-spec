from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from app.db import (
    fetch_all_bookings,
    fetch_booking,
    fetch_confirmations,
    fetch_confirmed_ids,
    fetch_flights_for_route,
    fetch_latest_suggestions_map,
    record_confirmation,
    save_suggestion,
)
from app.llm import generate_llm_suggestion
from app.models import (
    ConfirmationRecord,
    ConfirmRequest,
    RebookingSuggestion,
    SuggestRequest,
    WaitingBookingItem,
    WaitingListResponse,
)
from app.rules import (
    build_deterministic_suggestion,
    filter_candidate_flights,
    is_out_of_scope,
)

app = FastAPI(
    title="Southwest Denver Storm Rebooking Service",
    description=(
        "Reads cancelled bookings and flight availability from Supabase, enforces SPEC.md rules "
        "in code before calling OpenRouter, and records agent confirmations."
    ),
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/rebookings/waiting", response_model=WaitingListResponse)
def list_waiting_bookings(
    limit: int | None = Query(default=None, ge=1, le=500),
) -> WaitingListResponse:
    """Return every unconfirmed cancelled booking ordered by newest cancellation_time first."""
    bookings = fetch_all_bookings()
    confirmed_ids = fetch_confirmed_ids()
    latest_suggestions = fetch_latest_suggestions_map()

    waiting_items: list[WaitingBookingItem] = []
    for booking in bookings:
        if booking.booking_id in confirmed_ids:
            continue
        waiting_items.append(
            WaitingBookingItem(
                booking=booking,
                suggestion=latest_suggestions.get(booking.booking_id),
            )
        )

    total_waiting = len(waiting_items)
    if limit is not None:
        waiting_items = waiting_items[:limit]

    return WaitingListResponse(
        total_waiting=total_waiting,
        total_confirmed=len(confirmed_ids),
        items=waiting_items,
    )


@app.get("/rebookings/confirmed", response_model=list[ConfirmationRecord])
def list_confirmed_bookings() -> list[ConfirmationRecord]:
    return fetch_confirmations()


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
        return save_suggestion("rules-engine", suggestion)

    flights = fetch_flights_for_route(booking.origin_airport, booking.destination_airport)
    candidates = filter_candidate_flights(booking, flights)

    if req.use_llm and candidates:
        suggestion, model_name = generate_llm_suggestion(booking, candidates, flights)
    else:
        suggestion = build_deterministic_suggestion(booking, flights)
        model_name = "rules-engine"

    return save_suggestion(model_name, suggestion)


@app.post("/rebookings/{booking_id}/confirm", response_model=ConfirmationRecord)
def confirm_rebooking(booking_id: str, body: ConfirmRequest | None = None) -> ConfirmationRecord:
    req = body or ConfirmRequest()
    booking = fetch_booking(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail=f"Booking {booking_id} not found")

    latest_map = fetch_latest_suggestions_map()
    suggestion = latest_map.get(booking_id)
    if suggestion is None:
        flights = fetch_flights_for_route(booking.origin_airport, booking.destination_airport)
        suggestion = build_deterministic_suggestion(booking, flights)
        suggestion = save_suggestion("rules-engine", suggestion)

    return record_confirmation(
        booking=booking,
        suggestion=suggestion,
        confirmed_by=req.confirmed_by,
        notes=req.notes,
        suggestion_id=req.suggestion_id or suggestion.suggestion_id,
    )
