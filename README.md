# Southwest Denver Storm Rebooking Suggestion Service

A FastAPI + Supabase + OpenRouter service that implements [REBOOKING_SPEC.md](./REBOOKING_SPEC.md) for the Denver Storm Waiver (Nov 2026).

> **Boundary:** This service only prepares options and displays applicable rules. It **never** overrides `waiver_eligible`, approves exceptions, assigns seat numbers, promises seat moves, or confirms a booking. Every response sets `requires_agent_confirmation: true`.

## Architecture

- **Database:** Supabase Postgres ([supabase/schema.sql](./supabase/schema.sql))
  - `cancelled_bookings` (19 columns): `booking_id`, `party_size`, `lead_passenger_name`, `cancelled_flight_no`, `origin_airport`, `destination_airport`, `scheduled_departure`, `cancellation_time`, `fare_class`, `fare_paid_usd`, `waiver_eligible`, `onward_connection_flight_no`, `has_checked_bags`, `needs_wheelchair_assist`, `travels_with_infant`, `loyalty_tier`, `hotel_voucher_issued`, `earliest_acceptable_departure`, `agent_note`
  - `flight_availability` (12 columns): `flight_no`, `origin_airport`, `destination_airport`, `departure_datetime`, `arrival_datetime`, `aircraft_type`, `open_seats_total`, `open_seats_adjacent_max`, `fare_class_open`, `base_fare_usd`, `flight_status`, `weather_risk_flag`
  - `rebooking_suggestions`: audit log of generated suggestions (`booking_id`, `model_name`, `suggestion_json`, `requires_agent_confirmation`, `created_at`)
- **Backend:** FastAPI ([app/main.py](./app/main.py))
  - `GET /health`
  - `POST /rebookings/{booking_id}/suggest` (accepts optional `requested_departure_date`, `requested_origin_airport`, `requested_destination_airport`, `use_llm`)
- **Filtering & guardrails:** [app/rules.py](./app/rules.py) applies R2–R14 deterministically before calling the model, and [app/llm.py](./app/llm.py) re-enforces `waiver_eligible`, `requires_agent_confirmation: true`, and `documentation_line: null` for non-covered bookings.

## Split-Party Suggestion Example (`BKG-10003`)

Verified output from `build_deterministic_suggestion` when no single flight fits all 4 passengers (3 placed on `WN1027` + 1 on `WN1052`, both flagged delayed/weather-risk, both carrying the waiver documentation line, and zero fare difference/change fee):

```json
{
  "booking_id": "BKG-10003",
  "status": "proposed",
  "requires_agent_confirmation": true,
  "route_to_revenue_management": false,
  "waiver_eligible": true,
  "party_size": 4,
  "is_split": true,
  "legs": [
    {
      "flight_no": "WN1027",
      "origin_airport": "DEN",
      "destination_airport": "MCO",
      "departure_datetime": "2026-11-18T17:45",
      "arrival_datetime": "2026-11-18T23:40",
      "passengers_assigned": 3,
      "fare_class_open": "Wanna Get Away",
      "flight_status": "delayed",
      "delayed_flag": true,
      "weather_risk_flag": true,
      "open_seats_total": 3,
      "open_seats_adjacent_max": 1,
      "seating_note": "3 open seats total, max 1 adjacent — cannot confirm all 3 seated together; do not promise seat moves.",
      "documentation_line": "STORM WAIVER DEN NOV26 - WN3030"
    },
    {
      "flight_no": "WN1052",
      "origin_airport": "DEN",
      "destination_airport": "MCO",
      "departure_datetime": "2026-11-19T09:00",
      "arrival_datetime": "2026-11-19T14:55",
      "passengers_assigned": 1,
      "fare_class_open": "Wanna Get Away",
      "flight_status": "delayed",
      "delayed_flag": true,
      "weather_risk_flag": true,
      "open_seats_total": 2,
      "open_seats_adjacent_max": 1,
      "seating_note": "2 open seats total, up to 1 adjacent — accommodates 1 passenger(s) together (no specific seat numbers assigned).",
      "documentation_line": "STORM WAIVER DEN NOV26 - WN3030"
    }
  ],
  "pricing": {
    "fare_paid_usd": 1096.8,
    "fare_difference_usd": 0.0,
    "change_fee_usd": 0.0,
    "rule_basis": "R8/R9 — Waiver eligible: fare_paid_usd carries over, no fare difference in either direction, fare class may differ, no change fee."
  },
  "flags": [
    "AGENT_NOTE: Party of 4 must sit together.",
    "DELAYED_FLIGHT: WN1027 is currently delayed (R14).",
    "WEATHER_RISK: WN1027 has weather_risk_flag=true.",
    "ADJACENCY_LIMIT: WN1027 has max 1 adjacent for 3 assigned passenger(s).",
    "DELAYED_FLIGHT: WN1052 is currently delayed (R14).",
    "WEATHER_RISK: WN1052 has weather_risk_flag=true.",
    "SPLIT_PARTY: Proposed split (3 on WN1027 + 1 on WN1052). Customer must confirm each split leg."
  ],
  "agent_checklist": [
    "Confirm customer accepts the rebooking, including each split leg.",
    "Confirm the request is in scope (18–23 Nov 2026, original airport pair) or routed to Revenue Management.",
    "Record the documentation line on each flight (waiver-eligible bookings only).",
    "Verify the quoted fare position matches the Bulletin text, not memory."
  ],
  "rules_cited": ["R2", "R3", "R4", "R5", "R6", "R11", "R8", "R9", "R12", "R14"],
  "rationale": "No single flight can seat all 4 passengers. Proposed split keeping the largest group together (3 on WN1027 + 1 on WN1052). Each leg passes R3–R6 and carries the waiver documentation line (R12)."
}
```

## Key Prompt Excerpt

From [app/prompt.py](./app/prompt.py):

```text
Hard filtering rules (already pre-filtered in SQL/code, never violate):
- R2: Treat waiver_eligible as read-only truth.
- R3: Travel must depart 2026-11-18 through 2026-11-23 inclusive.
- R4: Keep exact origin_airport and destination_airport.
- R5: NEVER use a flight with flight_status == 'cancelled'.
- R6: departure_datetime must be >= earliest_acceptable_departure.
- R7: Out-of-scope date or airport-pair requests must NOT be rebooked; set status='out_of_scope' and route_to_revenue_management=true.
- R14: Keep delayed flights as candidates, but explicitly set delayed_flag=true and flag them so the agent can weigh the risk.

Seating & party-handling rules (distinguish open_seats_total vs open_seats_adjacent_max):
1. Prefer one flight where open_seats_total >= party_size AND open_seats_adjacent_max >= party_size.
2. If a single flight has open_seats_total >= party_size BUT open_seats_adjacent_max < party_size
   (e.g., family of 4 with only 3 adjacent seats), do NOT pretend all passengers sit together.
   Explicitly flag the adjacency limit in seating_note and flags, and never promise seat moves.
3. If no single flight fits the whole party, propose a split (R11) across valid flights that EACH pass R3–R6,
   keeping the largest possible group together (e.g., 3+1 before 2+2).
   Ensure sum(passengers_assigned) == party_size.
   Every eligible split leg keeps R8–R9 and carries its own documentation_line (R12).
```

## Setup & Usage

1. **Install dependencies:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. **Configure environment:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Set `SUPABASE_URL`, `SUPABASE_KEY`, `OPENROUTER_API_KEY`, and optionally `OPENROUTER_MODEL`.
3. **Create Supabase tables:**
   Run [supabase/schema.sql](./supabase/schema.sql) in the Supabase SQL Editor.
4. **Seed CSV data:**
   ```powershell
   python -m scripts.seed_supabase data/cancelled_bookings.csv data/flight_availability.csv
   ```
5. **Run the API:**
   ```powershell
   uvicorn app.main:app --reload
   ```
6. **Run acceptance tests (T1–T5 + adjacency limit):**
   ```powershell
   python -c "import importlib; t = importlib.import_module('tests.test_rules'); [getattr(t, n)() for n in sorted(dir(t)) if n.startswith('test_')]; print('ALL 6 TESTS PASSED')"
   ```
