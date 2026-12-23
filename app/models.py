from typing import Literal, Optional
from pydantic import BaseModel, Field

SuggestionStatus = Literal["ready_to_confirm", "split_party_confirm", "no_option_found"]


class Booking(BaseModel):
    booking_id: str
    party_size: int = Field(gt=0)
    lead_passenger_name: str
    cancelled_flight_no: str
    origin_airport: str
    destination_airport: str
    scheduled_departure: str
    cancellation_time: str
    fare_class: str
    fare_paid_usd: float
    waiver_eligible: bool
    onward_connection_flight_no: Optional[str] = None
    has_checked_bags: bool = False
    needs_wheelchair_assist: bool = False
    travels_with_infant: bool = False
    loyalty_tier: Optional[str] = None
    hotel_voucher_issued: bool = False
    earliest_acceptable_departure: str
    agent_note: Optional[str] = None


class FlightAvailability(BaseModel):
    flight_no: str
    origin_airport: str
    destination_airport: str
    departure_datetime: str
    arrival_datetime: str
    aircraft_type: str
    open_seats_total: int = Field(ge=0)
    open_seats_adjacent_max: int = Field(ge=0)
    fare_class_open: str
    base_fare_usd: float
    flight_status: Literal["scheduled", "delayed", "cancelled"]
    weather_risk_flag: bool = False


class SuggestedLeg(BaseModel):
    flight_no: str
    origin_airport: str
    destination_airport: str
    departure_datetime: str
    arrival_datetime: str
    passengers_assigned: int = Field(gt=0)
    includes_lead_passenger: bool = False
    seated_together: bool = True
    fare_class_open: str
    flight_status: str
    delayed_flag: bool
    weather_risk_flag: bool
    open_seats_total: int
    open_seats_adjacent_max: int
    seating_note: str
    documentation_line: Optional[str] = None


class PricingInfo(BaseModel):
    fare_paid_usd: float
    fare_difference_usd: Optional[float] = None
    change_fee_usd: float = 0.0
    rule_basis: str


class RebookingSuggestion(BaseModel):
    booking_id: str
    suggestion_id: Optional[str] = None
    suggestion_status: SuggestionStatus
    requires_agent_confirmation: Literal[True] = True
    route_to_revenue_management: bool = False
    waiver_eligible: bool
    party_size: int
    is_split: bool
    legs: list[SuggestedLeg]
    pricing: PricingInfo
    flags: list[str]
    agent_checklist: list[str]
    rules_cited: list[str]
    rationale: str
    model_name: Optional[str] = None
    generated_at: Optional[str] = None


class SuggestRequest(BaseModel):
    requested_departure_date: Optional[str] = None
    requested_origin_airport: Optional[str] = None
    requested_destination_airport: Optional[str] = None
    use_llm: bool = True


class ConfirmRequest(BaseModel):
    confirmed_by: str = Field(min_length=1, max_length=120)
    suggestion_id: Optional[str] = None


class RouteRMRequest(BaseModel):
    routed_by: str = Field(min_length=1, max_length=120)


class WaitingBookingItem(BaseModel):
    booking: Booking
    suggestion: RebookingSuggestion
    routed_to_rm: bool = False
    routed_by: Optional[str] = None


class WaitingListResponse(BaseModel):
    total_waiting: int
    total_confirmed: int
    items: list[WaitingBookingItem]


class ConfirmationRecord(BaseModel):
    id: Optional[str] = None
    booking_id: str
    suggestion_id: Optional[str] = None
    suggestion_status: SuggestionStatus
    confirmed_by: str
    legs_json: list[dict] = Field(default_factory=list)
    notes: Optional[str] = None
    confirmed_at: str
    lead_passenger_name: Optional[str] = None
    party_size: Optional[int] = None
    origin_airport: Optional[str] = None
    destination_airport: Optional[str] = None
    waiver_eligible: Optional[bool] = None
