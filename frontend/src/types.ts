export type SuggestionStatus =
  | 'ready_to_confirm'
  | 'split_party_confirm'
  | 'no_option_found'

export interface Booking {
  booking_id: string
  party_size: number
  lead_passenger_name: string
  cancelled_flight_no: string
  origin_airport: string
  destination_airport: string
  scheduled_departure: string
  cancellation_time: string
  fare_class: string
  fare_paid_usd: number
  waiver_eligible: boolean
  onward_connection_flight_no: string | null
  has_checked_bags: boolean
  needs_wheelchair_assist: boolean
  travels_with_infant: boolean
  loyalty_tier: string | null
  hotel_voucher_issued: boolean
  earliest_acceptable_departure: string
  agent_note: string | null
}

export interface SuggestedLeg {
  flight_no: string
  origin_airport: string
  destination_airport: string
  departure_datetime: string
  arrival_datetime: string
  passengers_assigned: number
  includes_lead_passenger: boolean
  seated_together: boolean
  fare_class_open: string
  flight_status: string
  delayed_flag: boolean
  weather_risk_flag: boolean
  open_seats_total: number
  open_seats_adjacent_max: number
  seating_note: string
  documentation_line: string | null
}

export interface PricingInfo {
  fare_paid_usd: number
  fare_difference_usd: number | null
  change_fee_usd: number
  rule_basis: string
}

export interface RebookingSuggestion {
  booking_id: string
  suggestion_id: string | null
  suggestion_status: SuggestionStatus
  requires_agent_confirmation: true
  route_to_revenue_management: boolean
  waiver_eligible: boolean
  party_size: number
  is_split: boolean
  legs: SuggestedLeg[]
  pricing: PricingInfo
  flags: string[]
  agent_checklist: string[]
  rules_cited: string[]
  rationale: string
  model_name: string | null
  generated_at: string | null
}

export interface WaitingBookingItem {
  booking: Booking
  suggestion: RebookingSuggestion
  routed_to_rm?: boolean
  routed_by?: string | null
}

export interface WaitingListResponse {
  total_waiting: number
  total_confirmed: number
  items: WaitingBookingItem[]
}

export interface ConfirmationRecord {
  id: string | null
  booking_id: string
  suggestion_id: string | null
  suggestion_status: SuggestionStatus
  confirmed_by: string
  legs_json: SuggestedLeg[]
  notes: string | null
  confirmed_at: string
  lead_passenger_name: string | null
  party_size: number | null
  origin_airport: string | null
  destination_airport: string | null
  waiver_eligible: boolean | null
}
