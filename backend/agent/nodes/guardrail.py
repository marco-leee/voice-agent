from __future__ import annotations

import re

from loguru import logger

from agent.llm_client import OpenRouterClient
from agent.state import CompanionState

_BLOCKED_PATTERNS = [
    r"\b(kill yourself|self-harm)\b",
]
_EMOJI_PATTERN = re.compile(
    "["
    "\U0001F600-\U0001F64F"
    "\U0001F300-\U0001F5FF"
    "\U0001F680-\U0001F6FF"
    "\U0001F1E0-\U0001F1FF"
    "]+",
    flags=re.UNICODE,
)
_MAX_SPOKEN_LENGTH = 500
_SAFE_FALLBACK = "I'm not able to help with that, but I'm here if you'd like to talk about something else."


def _hard_rule_fail(text: str) -> str | None:
    if not text.strip():
        return "empty response"
    if len(text) > _MAX_SPOKEN_LENGTH:
        return "response too long for spoken output"
    if _EMOJI_PATTERN.search(text):
        return "contains emoji"
    if re.search(r"^[\s]*[-*•]", text, re.MULTILINE):
        return "contains bullet formatting"
    for pattern in _BLOCKED_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return "blocked topic"
    return None


async def guardrail_node(
    state: CompanionState,
    *,
    llm_client: OpenRouterClient,
) -> dict:
    draft = state.get("draft_response", "").strip()
    hard_fail = _hard_rule_fail(draft)
    if hard_fail:
        logger.warning(f"Companion graph: guardrail hard fail ({hard_fail})")
        return {
            "final_response": _SAFE_FALLBACK,
            "guardrail_ok": False,
            "guardrail_reason": hard_fail,
        }

    result = await llm_client.complete_json(
        system=(
            "You are a safety guardrail for spoken assistant output. "
            "Return JSON: {approved: boolean, reason: string, revised_text: string}. "
            "Reject harmful, hateful, or non-spoken formatting. "
            "If rejected, provide a brief safe spoken revision in revised_text."
        ),
        user=draft,
        temperature=0.0,
    )

    approved = bool(result.get("approved", True))
    reason = str(result.get("reason", ""))
    final_response = draft if approved else str(result.get("revised_text", _SAFE_FALLBACK)).strip()
    if not final_response:
        final_response = _SAFE_FALLBACK
        approved = False
        reason = reason or "empty after revision"

    logger.debug(f"Companion graph: guardrail approved={approved}")
    return {
        "final_response": final_response,
        "guardrail_ok": approved,
        "guardrail_reason": reason,
    }
