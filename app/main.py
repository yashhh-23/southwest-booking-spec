from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from app.db import (
    fetch_all_bookings,
    fetch_all_flights,
    fetch_booking,
    fetch_confirmation_for_booking,
    fetch_confirmation_status_map,
    fetch_confirmations,
    fetch_flights_for_route,
    fetch_latest_suggestions_map,
    fetch_suggestion_by_id,
    record_confirmation,
    save_suggestion,
)
from app.llm import generate_llm_suggestion
from app.models import (
    ConfirmationRecord,
    ConfirmRequest,
    RebookingSuggestion,
    RouteRMRequest,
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
    version="1.2.0",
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
    """Return every waiting booking ordered newest cancellation_time first.
    Confirmed bookings leave the waiting list; no_option_found bookings routed to RM stay visible."""
    bookings = fetch_all_bookings()
    status_map = fetch_confirmation_status_map()
    latest_suggestions = fetch_latest_suggestions_map()

    confirmed_ids = {
        bid for bid, row in status_map.items() if row.get("suggestion_status") != "no_option_found"
    }
    flights_by_route: dict[tuple[str, str], list] | None = None
    all_flights_cache = None

    waiting_items: list[WaitingBookingItem] = []
    for booking in bookings:
        if booking.booking_id in confirmed_ids:
            continue
        suggestion = latest_suggestions.get(booking.booking_id)
        if suggestion is None:
            if flights_by_route is None:
                all_flights_cache = fetch_all_flights()
                flights_by_route = {}
                for f in all_flights_cache:
                    flights_by_route.setdefault(
                        (f.origin_airport.upper(), f.destination_airport.upper()), []
                    ).append(f)
            route_flights = flights_by_route.get(
                (booking.origin_airport.upper(), booking.destination_airport.upper()), []
            )
            suggestion = build_deterministic_suggestion(
                booking, route_flights, all_flights=all_flights_cache
            )
        rm_row = status_map.get(booking.booking_id)
        is_routed_rm = bool(rm_row and rm_row.get("suggestion_status") == "no_option_found")
        waiting_items.append(
            WaitingBookingItem(
                booking=booking,
                suggestion=suggestion,
                routed_to_rm=is_routed_rm,
                routed_by=rm_row.get("confirmed_by") if is_routed_rm and rm_row else None,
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
    return [
        rec for rec in fetch_confirmations() if rec.suggestion_status != "no_option_found"
    ]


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

    all_flights = fetch_all_flights() if booking.onward_connection_flight_no else None
    flights = (
        [
            f
            for f in all_flights
            if f.origin_airport.upper() == booking.origin_airport.upper()
            and f.destination_airport.upper() == booking.destination_airport.upper()
        ]
        if all_flights is not None
        else fetch_flights_for_route(booking.origin_airport, booking.destination_airport)
    )
    candidates = filter_candidate_flights(booking, flights)

    if req.use_llm and candidates:
        suggestion, model_name = generate_llm_suggestion(
            booking, candidates, flights, all_flights=all_flights
        )
    else:
        suggestion = build_deterministic_suggestion(booking, flights, all_flights=all_flights)
        model_name = "rules-engine"

    return save_suggestion(model_name, suggestion)


@app.post("/rebookings/{booking_id}/confirm", response_model=ConfirmationRecord)
def confirm_rebooking(booking_id: str, body: ConfirmRequest) -> ConfirmationRecord:
    booking = fetch_booking(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail=f"Booking {booking_id} not found")

    existing = fetch_confirmation_for_booking(booking_id)
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Booking {booking_id} has already been recorded ({existing.get('suggestion_status')}).",
        )

    suggestion = None
    if body.suggestion_id:
        row = fetch_suggestion_by_id(body.suggestion_id)
        if not row or row.get("booking_id") != booking_id:
            raise HTTPException(
                status_code=400,
                detail=f"Suggestion {body.suggestion_id} does not belong to booking {booking_id}.",
            )
        payload = dict(row.get("suggestion_json") or {})
        payload["booking_id"] = booking_id
        payload["suggestion_id"] = row.get("id")
        payload["model_name"] = row.get("model_name")
        payload["requires_agent_confirmation"] = True
        suggestion = RebookingSuggestion.model_validate(payload)
    else:
        suggestion = fetch_latest_suggestions_map().get(booking_id)

    if suggestion is None:
        all_flights = fetch_all_flights() if booking.onward_connection_flight_no else None
        flights = (
            [
                f
                for f in all_flights
                if f.origin_airport.upper() == booking.origin_airport.upper()
                and f.destination_airport.upper() == booking.destination_airport.upper()
            ]
            if all_flights is not None
            else fetch_flights_for_route(booking.origin_airport, booking.destination_airport)
        )
        suggestion = save_suggestion(
            "rules-engine",
            build_deterministic_suggestion(booking, flights, all_flights=all_flights),
        )

    if suggestion.suggestion_status == "no_option_found":
        raise HTTPException(
            status_code=400,
            detail="Cannot confirm a no_option_found booking. Use /route-rm instead.",
        )

    return record_confirmation(
        booking=booking,
        suggestion=suggestion,
        confirmed_by=body.confirmed_by.strip(),
        suggestion_id=suggestion.suggestion_id,
    )


@app.post("/rebookings/{booking_id}/route-rm", response_model=ConfirmationRecord)
def route_to_revenue_management(booking_id: str, body: RouteRMRequest) -> ConfirmationRecord:
    """Record that a no_option_found booking was routed to Revenue Management.
    The booking stays visible in the waiting queue."""
    booking = fetch_booking(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail=f"Booking {booking_id} not found")

    existing = fetch_confirmation_for_booking(booking_id)
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Booking {booking_id} already has a recorded action ({existing.get('suggestion_status')}).",
        )

    suggestion = fetch_latest_suggestions_map().get(booking_id)
    if suggestion is None:
        all_flights = fetch_all_flights() if booking.onward_connection_flight_no else None
        flights = (
            [
                f
                for f in all_flights
                if f.origin_airport.upper() == booking.origin_airport.upper()
                and f.destination_airport.upper() == booking.destination_airport.upper()
            ]
            if all_flights is not None
            else fetch_flights_for_route(booking.origin_airport, booking.destination_airport)
        )
        suggestion = save_suggestion(
            "rules-engine",
            build_deterministic_suggestion(booking, flights, all_flights=all_flights),
        )

    return record_confirmation(
        booking=booking,
        suggestion=suggestion,
        confirmed_by=body.routed_by.strip(),
        notes="Routed to Revenue Management (no flight met rules).",
        suggestion_id=suggestion.suggestion_id,
    )
