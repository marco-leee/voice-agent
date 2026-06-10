from typing import Any, TypedDict


class CompanionState(TypedDict, total=False):
    room_id: str
    messages: list[dict[str, Any]]
    user_text: str
    intent: str
    emotions: list[str]
    intent_confidence: float
    memory_snippets: list[str]
    plan: str
    draft_response: str
    final_response: str
    guardrail_ok: bool
    guardrail_reason: str
    openai_tools: list[dict[str, Any]]


VOICE_STYLE_INSTRUCTION = (
    "Keep responses brief and conversational. "
    "Your responses will be spoken aloud, so avoid emojis, bullet points, or "
    "other formatting that cannot be spoken."
)
