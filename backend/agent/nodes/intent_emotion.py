from __future__ import annotations

from loguru import logger

from agent.llm_client import OpenRouterClient
from agent.state import CompanionState


async def analyze_intent_emotion_node(
    state: CompanionState,
    *,
    llm_client: OpenRouterClient,
) -> dict:
    user_text = state.get("user_text", "")
    logger.debug(f"Companion graph: analyze_intent_emotion for '{user_text[:80]}'")

    result = await llm_client.complete_json(
        system=(
            "Analyze the user's latest utterance for a voice companion. "
            "Return JSON with keys: intent (short phrase), emotions (array of 1-3 "
            "emotion labels), confidence (0-1 float)."
        ),
        user=user_text,
    )

    return {
        "intent": str(result.get("intent", "general conversation")),
        "emotions": [str(e) for e in result.get("emotions", ["neutral"])][:3],
        "intent_confidence": float(result.get("confidence", 0.5)),
    }
