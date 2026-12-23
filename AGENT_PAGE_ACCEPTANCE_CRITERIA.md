# Agent Rebooking Page: Handoff Acceptance Criteria

These are the conditions the agent rebooking page must meet to be accepted at the final prototype handoff review on 18 December 2026.

## What an agent must be able to do on one screen

The page has one list of every cancelled booking still waiting for rebooking. The list is read from Supabase through the rebooking service. The newest `cancellation_time` comes first. Each suggestion comes from the rebooking service's call to the OpenRouter model. A suggestion written into the page as fixed text does not count.

| Where | What must be visible or possible |
|---|---|
| Each list row | `booking_id`, `lead_passenger_name`, `party_size`, `origin_airport`, `destination_airport`, `earliest_acceptable_departure` |
| Each list row | Exactly one suggested rebooking, its `suggestion_status` (`ready_to_confirm`, `split_party_confirm` or `no_option_found`), and a Confirm button beside it |
| Opened booking, same screen | Target `flight_no`, its `departure_datetime`, `open_seats_total`, `open_seats_adjacent_max` (the largest block of seats side by side), and whether `waiver_eligible` is true for this booking |
| Opened booking, same screen | The short reason the model gave for the suggestion |
| `no_option_found` booking | Still opens. It states plainly that no flight met the rules. It must not show an empty panel or a spinner that never ends |
| Confirm | Records the agent's confirmation against the booking through the rebooking service. The booking then leaves the waiting list |

An agent must never need to open a second screen, tab or tool to check seats, the departure time or waiver status before clicking Confirm. The assistant only suggests. It never books the flight. Confirm records the agent's decision, and the booking is made through Southwest's own systems.

A suggested flight must also follow the rules in SPEC.md. Its `departure_datetime` must be at or after `earliest_acceptable_departure`. Its `flight_status` must not be `cancelled`. Its `open_seats_total` must be at or above `party_size`, unless the split party rule applies. Only `waiver_eligible = true` bookings are rebooked under the storm travel waiver with no fare difference. Every other booking keeps its original `fare_class` rules.

## The split-party case Rosalind will open

Rosalind Mkhize will pick a booking with `party_size` 4 whose best available flight has `open_seats_adjacent_max` of 3. This booking must show `suggestion_status` `split_party_confirm`. The opened booking must show:

- that three passengers, including the lead passenger, are seated together on that flight, along with the flight's `flight_no`;
- the `flight_no` and `departure_datetime` of the other acceptable flight the fourth passenger is placed on.

That second flight must meet the same departure, status, seat and waiver rules. A suggestion that puts all four on the three-seat flight fails. So does any suggestion using a flight with fewer open seats than the passengers assigned to it. The booking stays in the list until the agent clicks Confirm. It is never confirmed automatically because a split was found.

## How the open-to-confirm clock is timed in the acceptance run

Rosalind rebooks five cancelled itineraries in a row on the page. She chooses them herself, and one of the five is a `split_party_confirm` case. The clock for each itinerary starts when she opens it and stops when she clicks Confirm. This is the same clock used for the hand-worked baseline of about 14 agent minutes per itinerary.

| Measure | Accepted at |
|---|---|
| Average across the five itineraries | Under 7 minutes |
| Any single itinerary | No more than 9 minutes |

Each time is written down separately for each itinerary as it happens. Nobody averages the times in their head afterwards. The five figures go with the handoff.

Sign-off on 2026-12-18 is a 45-minute meeting. Each reviewer will ask one question:

| Reviewer | Question |
|---|---|
| Marcus Delgado | Does the repo hold everything the engagement scope promised: the service, the page and the linked readout? |
| Priya Ramanathan | Does every suggestion on the page follow SPEC.md, and does every minute figure in the readout cite a call log or INT-ROSALIND-01? |
| Nadia Ferris | Can an agent decide on every row without leaving the screen, including a `no_option_found` booking? |
| Rosalind Mkhize | Did my five timed itineraries come in under 7 minutes on average, with none over 9? |

## What must be reachable from the repo README

| Item | Requirement |
|---|---|
| Minutes readout | A link to the one-page minutes readout Google Doc. Anyone with the link can open it. The reviewers open it during the review |
| Screenshot | The page with the family of four's suggestion confirmed and labelled `split_party_confirm` |
| Running locally | How to start the rebooking service and the page on a local machine |
| Environment values | Which values are needed for the Supabase connection and the OpenRouter model id. Names only, no real values |
| Rules | A pointer to SPEC.md as the rules the suggestions were built against |
| Claude Code instruction | The key instruction given to Claude Code for the page, quoted. Not a whole transcript |
| Changes to the AI's output | One or two lines naming a specific change made to, or rejection of, Claude Code's output, tied to these criteria or the split party rule |
| Secrets | No Supabase keys or OpenRouter keys anywhere in the repo. Craig Hollenbeck checks this |

Criteria owned by Nadia Ferris, Product Manager, Agent Tools, Southwest Digital Technology. Rosalind Mkhize, Senior Rebooking Agent, runs the timed test.
