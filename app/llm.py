import json
from openai import OpenAI
from app.config import get_settings
from app.models import Booking, FlightAvailability, RebookingSuggestion
from app.prompt import SYSTEM_PROMPT, build_user_prompt


def generate_llm_suggestion(
    booking: Booking, candidates: list[FlightAvailability]
) -> tuple[RebookingSuggestion, str]:
    settings = get_settings()
    client = OpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )
    response = client.chat.completions.create(
        model=settings.openrouter_model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(booking, candidates)},
        ],
    )
    raw = response.choices[0].message.content or "{}"
    parsed = json.loads(raw)
    # Hard safety guardrail: never allow the model to auto-confirm or override eligibility
    parsed["booking_id"] = booking.booking_id
    parsed["waiver_eligible"] = booking.waiver_eligible
    parsed["party_size"] = booking.party_size
    parsed["requires_agent_confirmation"] = True
    if not booking.waiver_eligible:
        for leg in parsed.get("legs", []):
            leg["documentation_line"] = None
    return RebookingSuggestion.model_validate(parsed), settings.openrouter_model
