from __future__ import annotations

from loguru import logger

from agent.llm_client import OpenRouterClient
from agent.state import CompanionState, VOICE_STYLE_INSTRUCTION


async def plan_node(
    state: CompanionState,
    *,
    llm_client: OpenRouterClient,
) -> dict:
    memories = state.get("memory_snippets", [])
    tools = state.get("openai_tools", [])
    tool_names = [
        tool.get("function", {}).get("name", "")
        for tool in tools
        if tool.get("function", {}).get("name")
    ]

    memory_block = "\n".join(f"- {snippet}" for snippet in memories) or "No prior memories."
    tools_block = ", ".join(tool_names) if tool_names else "none"

    plan = await llm_client.complete_text(
        system=(
            "You are the planning module for a spoken voice companion. "
            f"{VOICE_STYLE_INSTRUCTION} "
            "Write a short action plan (2-4 sentences) for how the companion should respond. "
            "Mention whether a tool should be called and which one."
        ),
        user=(
            f"User said: {state.get('user_text', '')}\n"
            f"Intent: {state.get('intent', '')}\n"
            f"Emotions: {', '.join(state.get('emotions', []))}\n"
            f"Relevant memories:\n{memory_block}\n"
            f"Available tools: {tools_block}"
        ),
    )
    logger.debug(f"Companion graph: plan -> {plan[:120]}")
    return {"plan": plan}
