from __future__ import annotations

from loguru import logger

from agent.memory.store import InMemoryMemoryStore
from agent.state import CompanionState


async def retrieve_memory_node(
    state: CompanionState,
    *,
    memory_store: InMemoryMemoryStore,
) -> dict:
    room_id = state.get("room_id", "default")
    snippets = memory_store.retrieve(
        room_id,
        intent=state.get("intent", ""),
        user_text=state.get("user_text", ""),
        emotions=state.get("emotions", []),
    )
    logger.debug(f"Companion graph: retrieve_memory found {len(snippets)} snippets")
    return {"memory_snippets": snippets}
