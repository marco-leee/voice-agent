from __future__ import annotations

from typing import Any

from langgraph.config import get_stream_writer
from loguru import logger

from agent.llm_client import OpenRouterClient
from agent.state import CompanionState, VOICE_STYLE_INSTRUCTION
from agent.tools import ToolRegistry


async def generate_response_node(
    state: CompanionState,
    *,
    llm_client: OpenRouterClient,
    tool_registry: ToolRegistry,
) -> dict:
    writer = get_stream_writer()
    memories = state.get("memory_snippets", [])
    memory_block = "\n".join(f"- {snippet}" for snippet in memories) or "No prior memories."
    tools = state.get("openai_tools", [])

    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "You are a helpful voice companion. "
                f"{VOICE_STYLE_INSTRUCTION}\n"
                f"Action plan:\n{state.get('plan', '')}\n"
                f"Relevant memories:\n{memory_block}"
            ),
        },
        *[
            msg
            for msg in state.get("messages", [])
            if msg.get("role") in {"user", "assistant", "system"}
        ],
    ]

    draft_parts: list[str] = []

    if tools:
        completion = await llm_client.complete_with_tools(
            messages=messages,
            tools=tools,
        )
        tool_calls = completion.get("tool_calls", [])
        if tool_calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": completion.get("content"),
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"],
                            },
                        }
                        for call in tool_calls
                    ],
                }
            )
            for call in tool_calls:
                tool_result = await tool_registry.execute(call["name"], call["arguments"])
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": tool_result,
                    }
                )
            async for token in llm_client.stream_text(messages=messages):
                draft_parts.append(token)
                writer({"type": "token", "text": token})
        elif completion.get("content"):
            text = str(completion["content"])
            draft_parts.append(text)
            writer({"type": "token", "text": text})
    else:
        async for token in llm_client.stream_text(messages=messages):
            draft_parts.append(token)
            writer({"type": "token", "text": token})

    draft_response = "".join(draft_parts).strip()
    logger.debug(f"Companion graph: generate_response -> {draft_response[:120]}")
    return {"draft_response": draft_response}
