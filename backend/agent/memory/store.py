from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class MemoryEntry:
    user_text: str
    assistant_text: str
    intent: str
    emotions: list[str]
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class InMemoryMemoryStore:
    def __init__(self) -> None:
        self._rooms: dict[str, list[MemoryEntry]] = {}

    def store_turn(
        self,
        room_id: str,
        *,
        user_text: str,
        assistant_text: str,
        intent: str,
        emotions: list[str],
    ) -> None:
        self._rooms.setdefault(room_id, []).append(
            MemoryEntry(
                user_text=user_text,
                assistant_text=assistant_text,
                intent=intent,
                emotions=emotions,
            )
        )

    def retrieve(
        self,
        room_id: str,
        *,
        intent: str,
        user_text: str,
        emotions: list[str],
        limit: int = 5,
    ) -> list[str]:
        entries = self._rooms.get(room_id, [])
        if not entries:
            return []

        query_terms = _tokenize(" ".join([user_text, intent, *emotions]))
        scored: list[tuple[float, MemoryEntry]] = []
        for entry in entries:
            haystack = " ".join(
                [entry.user_text, entry.assistant_text, entry.intent, *entry.emotions]
            )
            score = _overlap_score(query_terms, _tokenize(haystack))
            if score > 0:
                scored.append((score, entry))

        scored.sort(key=lambda item: item[0], reverse=True)
        snippets: list[str] = []
        for _, entry in scored[:limit]:
            snippets.append(
                f"User said: {entry.user_text}. You replied: {entry.assistant_text}. "
                f"(intent={entry.intent}, emotions={', '.join(entry.emotions)})"
            )
        return snippets


def _tokenize(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9']+", text.lower()) if len(token) > 2}


def _overlap_score(query: set[str], haystack: set[str]) -> float:
    if not query or not haystack:
        return 0.0
    return len(query & haystack) / len(query)
