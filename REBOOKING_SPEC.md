# Rebooking Assistant Spec: Denver Storm Waiver (Nov 2026)

Sources: Storm Travel Waiver Fare Rules Bulletin (Denver, Nov 2026) ("Bulletin"); Denver Storm Rebooking Call Logs CL-001 to CL-060 ("Logs"); interview INT-ROSALIND-01 ("Interview"). Clause numbers refer to the Bulletin unless marked otherwise.

## 1. Purpose and boundary
The assistant prepares options and displays rules. It never decides eligibility, approves exceptions, or confirms a booking. The agent makes every decision and confirms with the customer. Eligibility is the `waiver_eligible` flag (1.4): display it, never override it.

## 2. Rules table

| # | Rule | Source |
|---|---|---|
| R1 | Cancellation must fall 15-18 Nov 2026 at an affected station | 1.1, 1.2 |
| R2 | Only `waiver_eligible = true` bookings get waiver treatment; the flag is the decision | 1.3, 1.4 |
| R3 | Rebooked travel departs 18-23 Nov 2026 inclusive | 2.1 |
| R4 | Keep the original origin and destination pair | 2.2 |
| R5 | Use only flights where `flight_status` is not cancelled | 2.3 |
| R6 | Use only flights departing at or after `earliest_acceptable_departure` | 2.4 |
| R7 | Out-of-scope requests (date, airport pair) go to Revenue Management | 2.5, 4.3 |
| R8 | Eligible: no fare difference either direction; `fare_paid_usd` carries over | 3.1, 3.2 |
| R9 | Eligible: fare class may differ from original; no change fee | 3.3, 3.4 |
| R10 | Non-covered: Section 4 change and fare-difference rules apply by `fare_class` | 4.1, 4.2 |
| R11 | Split party allowed when inventory does not fit the party; each member keeps R8-R9 | 3.5 |
| R12 | Eligible bookings record `STORM WAIVER DEN NOV26` plus original confirmation number, on each flight for a split | 3.6 |
| R13 | Non-covered bookings never record the documentation line | 4.4 |
| R14 | Flag delayed flights so the agent can weigh them | 2.3 (flight_status) |

## 3. Party handling (derived from R4-R6, R11)
1. Look for one flight that seats the whole party and passes R3-R6.
2. If none, propose splits that each pass R3-R6, keeping the most people together.
3. Do not promise seat moves.

## 4. Agent must confirm
- The customer accepts the rebooking, including each split.
- The request is in scope, or it has been routed to Revenue Management.
- The documentation line is recorded (eligible bookings).
- The quoted fare position matches the Bulletin text, not memory.

## 5. Out of scope
Aircraft seat assignment, seat moves, exceptions (no Bulletin basis).

## 6. Acceptance tests

| Test | Input | Expected output | Clause |
|---|---|---|---|
| T1 | Eligible single booking, valid flight | Show no fare difference, carry `fare_paid_usd`, no change fee; show doc line | R8, R9, R12 |
| T2 | Non-covered Anytime booking | Show Section 4 fare-difference rule; no doc line | R10, R13 |
| T3 | Eligible family of four, no four-seat flight | Propose split keeping most together; each booking shows doc line; no fare difference for any member | R11, R12 |
| T4 | Request for travel on 24 Nov | Do not offer rebooking; route to Revenue Management | R3, R7 |
| T5 | Cancelled flight in candidate list | Exclude from options | R5 |

## 7. Open questions (not in the Bulletin)
- Live seat availability: the Logs do not contain it. Source feed not specified.
- Seat moves on a full flight: no clause; Interview says the floor lead checks with the gate [00:13:43].
- Whether a split needs customer consent in writing: Bulletin silent; Interview shows the agent confirms [00:16:36].
- Who approves exceptions when a fare difference is disputed: Bulletin has none; Interview mentions a floor lead [00:07:05].
- Whether split bookings must be linked by booking number: Bulletin requires the line, not the link; Interview practice [00:14:34].
