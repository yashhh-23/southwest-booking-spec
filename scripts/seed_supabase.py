"""Load cancelled_bookings and flight_availability CSVs into Supabase."""

import csv
import sys
from pathlib import Path
from app.db import get_supabase


def _to_bool(val: str) -> bool:
    return val.strip().lower() == "true"


def _to_opt(val: str) -> str | None:
    stripped = val.strip()
    return stripped if stripped else None


def load_bookings(csv_path: Path) -> list[dict]:
    rows: list[dict] = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(
                {
                    "booking_id": r["booking_id"].strip(),
                    "party_size": int(r["party_size"]),
                    "lead_passenger_name": r["lead_passenger_name"].strip(),
                    "cancelled_flight_no": r["cancelled_flight_no"].strip(),
                    "origin_airport": r["origin_airport"].strip(),
                    "destination_airport": r["destination_airport"].strip(),
                    "scheduled_departure": r["scheduled_departure"].strip(),
                    "cancellation_time": r["cancellation_time"].strip(),
                    "fare_class": r["fare_class"].strip(),
                    "fare_paid_usd": float(r["fare_paid_usd"]),
                    "waiver_eligible": _to_bool(r["waiver_eligible"]),
                    "onward_connection_flight_no": _to_opt(r["onward_connection_flight_no"]),
                    "has_checked_bags": _to_bool(r["has_checked_bags"]),
                    "needs_wheelchair_assist": _to_bool(r["needs_wheelchair_assist"]),
                    "travels_with_infant": _to_bool(r["travels_with_infant"]),
                    "loyalty_tier": _to_opt(r["loyalty_tier"]),
                    "hotel_voucher_issued": _to_bool(r["hotel_voucher_issued"]),
                    "earliest_acceptable_departure": r["earliest_acceptable_departure"].strip(),
                    "agent_note": _to_opt(r["agent_note"]),
                }
            )
    return rows


def load_flights(csv_path: Path) -> list[dict]:
    rows: list[dict] = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r.get("departure_datetime") or len(r["departure_datetime"].strip()) < 10:
                print(f"Skipping incomplete flight row: {r.get('flight_no')}")
                continue
            rows.append(
                {
                    "flight_no": r["flight_no"].strip(),
                    "origin_airport": r["origin_airport"].strip(),
                    "destination_airport": r["destination_airport"].strip(),
                    "departure_datetime": r["departure_datetime"].strip(),
                    "arrival_datetime": r["arrival_datetime"].strip(),
                    "aircraft_type": r["aircraft_type"].strip(),
                    "open_seats_total": int(r["open_seats_total"]),
                    "open_seats_adjacent_max": int(r["open_seats_adjacent_max"]),
                    "fare_class_open": r["fare_class_open"].strip(),
                    "base_fare_usd": float(r["base_fare_usd"]),
                    "flight_status": r["flight_status"].strip(),
                    "weather_risk_flag": _to_bool(r["weather_risk_flag"]),
                }
            )
    return rows


def main() -> None:
    if len(sys.argv) != 3:
        print("Usage: python -m scripts.seed_supabase <bookings.csv> <flights.csv>")
        sys.exit(1)

    bookings = load_bookings(Path(sys.argv[1]))
    flights = load_flights(Path(sys.argv[2]))

    sb = get_supabase()
    sb.table("cancelled_bookings").upsert(bookings).execute()
    sb.table("flight_availability").upsert(flights).execute()
    print(f"Upserted {len(bookings)} bookings and {len(flights)} flights.")


if __name__ == "__main__":
    main()
