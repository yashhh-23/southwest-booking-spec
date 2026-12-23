-- Denver Storm Waiver (Nov 2026) Rebooking Service Schema

create table if not exists cancelled_bookings (
    booking_id text primary key,
    party_size integer not null check (party_size > 0),
    lead_passenger_name text not null,
    cancelled_flight_no text not null,
    origin_airport text not null,
    destination_airport text not null,
    scheduled_departure timestamptz not null,
    cancellation_time timestamptz not null,
    fare_class text not null,
    fare_paid_usd numeric(10, 2) not null,
    waiver_eligible boolean not null,
    onward_connection_flight_no text,
    has_checked_bags boolean not null default false,
    needs_wheelchair_assist boolean not null default false,
    travels_with_infant boolean not null default false,
    loyalty_tier text,
    hotel_voucher_issued boolean not null default false,
    earliest_acceptable_departure timestamptz not null,
    agent_note text
);

create index if not exists idx_bookings_cancel_time
    on cancelled_bookings (cancellation_time desc);

create table if not exists flight_availability (
    flight_no text primary key,
    origin_airport text not null,
    destination_airport text not null,
    departure_datetime timestamptz not null,
    arrival_datetime timestamptz not null,
    aircraft_type text not null,
    open_seats_total integer not null check (open_seats_total >= 0),
    open_seats_adjacent_max integer not null check (open_seats_adjacent_max >= 0),
    fare_class_open text not null,
    base_fare_usd numeric(10, 2) not null,
    flight_status text not null check (flight_status in ('scheduled', 'delayed', 'cancelled')),
    weather_risk_flag boolean not null default false
);

create index if not exists idx_flights_route_dep
    on flight_availability (origin_airport, destination_airport, departure_datetime);

create table if not exists rebooking_suggestions (
    id uuid primary key default gen_random_uuid(),
    booking_id text not null references cancelled_bookings(booking_id) on delete cascade,
    model_name text not null,
    suggestion_json jsonb not null,
    requires_agent_confirmation boolean not null default true,
    created_at timestamptz not null default now()
);

create index if not exists idx_suggestions_booking_created
    on rebooking_suggestions (booking_id, created_at desc);

create table if not exists rebooking_confirmations (
    id uuid primary key default gen_random_uuid(),
    booking_id text not null unique references cancelled_bookings(booking_id) on delete cascade,
    suggestion_id uuid references rebooking_suggestions(id) on delete set null,
    suggestion_status text not null check (suggestion_status in ('ready_to_confirm', 'split_party_confirm', 'no_option_found')),
    confirmed_by text not null default 'Rosalind Mkhize',
    legs_json jsonb not null default '[]'::jsonb,
    notes text,
    confirmed_at timestamptz not null default now()
);

create index if not exists idx_confirmations_confirmed_at
    on rebooking_confirmations (confirmed_at desc);
