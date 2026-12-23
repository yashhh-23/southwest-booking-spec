# Southwest Denver Storm Rebooking Service & Agent Desk

A full-stack **FastAPI + React + Supabase + OpenRouter** prototype implementing the Denver Storm Waiver (Nov 2026) rebooking assistant and single-screen agent rebooking page.

> **Boundary:** The service and UI only suggest options, surface rules, and record the agent's decision. They **never** book flights in Southwest's systems, override `waiver_eligible`, approve exceptions, assign seat numbers, promise seat moves, or auto-confirm a split party.

## Key Links & Handoff Artifacts

- **Rules specification:** [REBOOKING_SPEC.md](./REBOOKING_SPEC.md)
- **Agent page acceptance criteria:** [AGENT_PAGE_ACCEPTANCE_CRITERIA.md](./AGENT_PAGE_ACCEPTANCE_CRITERIA.md)
- **One-page minutes readout (Google Doc):** [Denver Storm Waiver (Nov 2026) — Rebooking Desk Minutes Readout](https://docs.google.com/document/d/1Z9dOcP5bk1Mf_2g5YQ1A5yKXctooT2pz4BMDYUB-0kQ/edit?usp=drivesdk)
- **Confirmed `split_party_confirm` screenshot:** ![Confirmed split_party_confirm for BKG-10011](./docs/confirmed-split-party.png)
- **`BKG-10011` split-party detail & gap view:** ![BKG-10011 split-party detail showing 5 hrs 55 mins gap and guardrail override](./docs/split-party-detail.png)

## What's Inside

- **Supabase schema & migration:** [supabase/migrations/20261223000000_init_schema.sql](./supabase/migrations/20261223000000_init_schema.sql) (canonical source; `supabase/schema.sql` points here)
  - `cancelled_bookings` (19 columns, indexed by `cancellation_time desc`)
  - `flight_availability` (12 columns, indexed by `origin_airport, destination_airport, departure_datetime`)
  - `rebooking_suggestions` (audit log of generated suggestions + `model_name`)
  - `rebooking_confirmations` (records agent confirmations so confirmed bookings leave the waiting list)
- **FastAPI rebooking service (`app/`):**
  - `GET /health`
  - `GET /rebookings/waiting` — waiting (unconfirmed) bookings ordered newest `cancellation_time` first with exactly one suggestion per row (generates a rules-engine fallback if uncached) and keeps `no_option_found` bookings routed to RM visible
  - `GET /rebookings/confirmed` — confirmed decision log (excludes `no_option_found` RM routings)
  - `POST /rebookings/{booking_id}/suggest` — pre-filters R3–R6 in [app/rules.py](./app/rules.py), calls OpenRouter via [app/llm.py](./app/llm.py), validates all hard invariants, and saves to Supabase
  - `POST /rebookings/{booking_id}/confirm` — verifies `suggestion_id` ownership, rejects already-confirmed bookings (`409`) and `no_option_found` bookings (`400`), and inserts the signed-in agent's confirmation
  - `POST /rebookings/{booking_id}/route-rm` — records Revenue Management routing for `no_option_found` bookings while keeping them visible in the waiting queue
- **React Agent Rebooking Page (`frontend/`):**
  - Single-screen master-detail workbench (`http://127.0.0.1:5173`)
  - Every row shows `booking_id`, `lead_passenger_name`, `party_size`, `origin_airport → destination_airport`, `earliest_acceptable_departure`, exactly one suggestion, `suggestion_status` (`ready_to_confirm`, `split_party_confirm`, or `no_option_found`), and a **Confirm** button
  - Opened booking (same screen) shows target `flight_no`, `departure_datetime`, `open_seats_total`, `open_seats_adjacent_max`, `waiver_eligible`, model rationale, waiver doc line (or `None` per R13), live open-to-confirm timer, and split-leg breakdown
  - `no_option_found` bookings (e.g., `BKG-10035`) still open and plainly state no flight met the rules

## Verified Split-Party Suggestion (`BKG-10011` — Family of 4)

For `BKG-10011` (`C. Mbeki`, `party_size = 4`, `DEN → LAX`, `earliest_acceptable_departure: 2026-11-18T09:00:00`), no single flight has 4 adjacent seats. The best flight (`WN1088`) has `open_seats_adjacent_max = 3`, so the service returns `split_party_confirm`:

- **Leg 1 (3 passengers, including lead passenger `C. Mbeki`):** `WN1088` · `2026-11-20T07:50` · `open_seats_total: 15`, `open_seats_adjacent_max: 3` · Doc line: `STORM WAIVER DEN NOV26 - WN3055`
- **Leg 2 (4th passenger, closest valid flight):** `WN1097` · `2026-11-20T13:45` (`5 hrs 55 mins` later) · `open_seats_total: 4`, `open_seats_adjacent_max: 2` · Doc line: `STORM WAIVER DEN NOV26 - WN3055`
- **Closest-flight guard & UI gap warning:** `validate_suggestion` rejects a split when a closer valid flight of equal or better delay/weather status exists (e.g., rejects `WN1017`, `1 day 18 hrs` earlier, when `WN1097` is available). The opened booking displays the exact split-flight time gap in the leg breakdown and above the **Confirm Split Rebooking** button, turning amber when the gap exceeds 6 hours.
- Pricing: `fare_paid_usd: 1248.00`, `fare_difference_usd: 0.00`, `change_fee_usd: 0.00` (R8/R9)
- Stays in the waiting list until the agent clicks **Confirm** (never auto-confirmed).

## Key Prompt Instruction (Quoted)

> "Build a single-screen React agent rebooking page backed by our FastAPI rebooking service and Supabase. Fetch all waiting (unconfirmed) cancelled bookings from Supabase via the FastAPI service, sorted by newest `cancellation_time` first. Render one row per waiting booking showing `booking_id`, `lead_passenger_name`, `party_size`, `origin_airport`, `destination_airport`, `earliest_acceptable_departure`, exactly one suggested rebooking, its `suggestion_status` (`ready_to_confirm`, `split_party_confirm`, or `no_option_found`), and a Confirm button beside it. For `split_party_confirm` (`party_size = 4`, best flight `open_seats_adjacent_max = 3`), show 3 passengers (including the lead passenger) together on that flight's `flight_no` and the 4th passenger on a second valid flight with its `flight_no` and `departure_datetime`. Clicking Confirm records the agent's decision via the FastAPI service and removes the booking from the waiting list."

## Changes / Rejections Made to AI Output

1. **Split-party rule fix:** The initial `app/rules.py` output placed all 4 passengers on a single flight whenever `open_seats_total >= 4`, even when `open_seats_adjacent_max` was `3`. That failed the handoff criteria, so it was rejected and replaced with mandatory `split_party_confirm` logic (plus an LLM validator) that places 3 including the lead on the primary flight and the 4th on a second valid flight closest in departure time.
2. **Supabase client shadowing fix:** The local `supabase/` CLI folder shadowed Python's `supabase` package namespace at runtime, so `app/db.py` was refactored to call Supabase's PostgREST API directly via `httpx`.

## Required Environment Variables (Names Only)

Set these in a local `.env` file (gitignored — **no real keys are stored in this repo**):

- `SUPABASE_URL` — Supabase project URL
- `SUPABASE_KEY` — Supabase API key used by the FastAPI backend
- `OPENROUTER_API_KEY` — OpenRouter API key
- `OPENROUTER_MODEL` — OpenRouter model id (defaults to `openai/gpt-4o-mini`; use a free-tier model id if the account has no credits)
- `OPENROUTER_BASE_URL` — OpenRouter API base URL (`https://openrouter.ai/api/v1`)
- `VITE_API_BASE_URL` _(optional, frontend)_ — defaults to `/api` (proxied to `http://127.0.0.1:8000` by Vite)

## Running Locally

### 1. Backend (FastAPI + Supabase)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # fill in your own keys
```

Create tables (run `supabase/migrations/20261223000000_init_schema.sql` via `supabase db push --remote=<PROJECT_REF>` or the Supabase SQL Editor), seed the CSVs, **generate one suggestion per booking**, and start FastAPI:

```powershell
python -m scripts.seed_supabase data/cancelled_bookings.csv data/flight_availability.csv
python -m scripts.generate_suggestions   # generates & stores one OpenRouter suggestion per booking (add --rules-only for offline testing)
python -m uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (React + Vite)

```powershell
cd frontend
npm install
npm run dev -- --port 5173
```

Open `http://127.0.0.1:5173`.

### 3. Tests

```powershell
python -m pytest -v
cd frontend; npm run build
```
