"""Generate and store OpenRouter suggestions for waiting bookings missing one."""

import sys
from app.db import (
    fetch_all_bookings,
    fetch_all_flights,
    fetch_confirmed_ids,
    fetch_latest_suggestions_map,
    save_suggestion,
)
from app.llm import generate_llm_suggestion
from app.rules import build_deterministic_suggestion, filter_candidate_flights


def main() -> None:
    use_llm = "--rules-only" not in sys.argv
    limit: int | None = None
    for arg in sys.argv[1:]:
        if arg.isdigit():
            limit = int(arg)

    bookings = fetch_all_bookings()
    confirmed = fetch_confirmed_ids()
    existing = fetch_latest_suggestions_map()
    all_flights = fetch_all_flights()

    by_route: dict[tuple[str, str], list] = {}
    for f in all_flights:
        by_route.setdefault((f.origin_airport.upper(), f.destination_airport.upper()), []).append(f)

    targets = [
        b for b in bookings if b.booking_id not in confirmed and b.booking_id not in existing
    ]
    if limit is not None:
        targets = targets[:limit]

    print(f"Generating suggestions for {len(targets)} waiting booking(s) (use_llm={use_llm})...")
    for idx, booking in enumerate(targets, 1):
        route_flights = by_route.get((booking.origin_airport.upper(), booking.destination_airport.upper()), [])
        candidates = filter_candidate_flights(booking, route_flights)
        if use_llm and candidates:
            suggestion, model_name = generate_llm_suggestion(
                booking, candidates, route_flights, all_flights=all_flights
            )
        else:
            suggestion = build_deterministic_suggestion(
                booking, route_flights, all_flights=all_flights
            )
            model_name = "rules-engine"
        save_suggestion(model_name, suggestion)
        print(
            f"[{idx}/{len(targets)}] {booking.booking_id} "
            f"({booking.origin_airport}->{booking.destination_airport}, p={booking.party_size}) "
            f"-> {suggestion.suggestion_status} ({model_name})"
        )


if __name__ == "__main__":
    main()
