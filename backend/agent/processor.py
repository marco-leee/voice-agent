from __future__ import annotations

import asyncio
import uuid
from typing import Any

from loguru import logger

from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMContextSummaryRequestFrame,
    LLMContextSummaryResultFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext, is_given
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils.context.llm_context_summarization import LLMContextSummarizationUtil

from agent.llm_client import OpenRouterClient
from agent.memory.store import InMemoryMemoryStore
from agent.state import CompanionState
from agent.tools import ToolRegistry


class CompanionAgentProcessor(FrameProcessor):
    def __init__(
        self,
        *,
        room_id: str,
        memory_store: InMemoryMemoryStore,
        graph: Any,
        llm_client: OpenRouterClient,
        tool_registry: ToolRegistry,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._room_id = room_id
        self._memory_store = memory_store
        self._graph = graph
        self._llm_client = llm_client
        self._tool_registry = tool_registry
        self._run_task: asyncio.Task | None = None
        self._summary_task: asyncio.Task | None = None

    def register_direct_function(self, handler: Any, **kwargs: Any) -> None:
        self._tool_registry.register_direct_function(handler, **kwargs)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, InterruptionFrame):
            await self._cancel_run()
        elif isinstance(frame, LLMContextSummaryRequestFrame):
            await self._handle_summary_request(frame)
        elif isinstance(frame, LLMContextFrame):
            await self._handle_context(frame)
        else:
            await self.push_frame(frame, direction)

    async def _cancel_run(self) -> None:
        if self._run_task and not self._run_task.done():
            self._run_task.cancel()
            try:
                await self._run_task
            except asyncio.CancelledError:
                pass
        self._run_task = None

    async def _handle_summary_request(self, frame: LLMContextSummaryRequestFrame) -> None:
        self._summary_task = self.create_task(self._generate_summary_task(frame))

    async def _generate_summary_task(self, frame: LLMContextSummaryRequestFrame) -> None:
        summary = ""
        last_index = -1
        error = None
        try:
            result = LLMContextSummarizationUtil.get_messages_to_summarize(
                frame.context, frame.min_messages_to_keep
            )
            if result is None:
                raise RuntimeError("No messages to summarize")

            messages, last_index = result
            transcript = "\n".join(
                f"{msg.get('role', 'unknown')}: {msg.get('content', '')}"
                for msg in messages
                if isinstance(msg.get("content"), str)
            )
            summary = await self._llm_client.complete_text(
                system=(
                    "Summarize this spoken conversation for future context. "
                    "Be concise and preserve key facts, preferences, and emotional tone."
                ),
                user=transcript,
                temperature=0.2,
            )
        except Exception as exc:
            error = f"Error generating context summary: {exc}"
            logger.error(error)

        await self.broadcast_frame(
            LLMContextSummaryResultFrame,
            request_id=frame.request_id,
            summary=summary,
            last_summarized_index=last_index,
            error=error,
        )
        self._summary_task = None

    async def _handle_context(self, frame: LLMContextFrame) -> None:
        user_text = _latest_user_text(frame.context)
        logger.debug(
            f"CompanionAgentProcessor: received LLMContextFrame "
            f"(user_text={user_text[:80]!r})"
        )
        await self._cancel_run()
        self._run_task = self.create_task(self._run_graph(frame.context))

    async def _run_graph(self, context: LLMContext) -> None:
        user_text = _latest_user_text(context)
        if not user_text:
            logger.warning("CompanionAgentProcessor: no user text in context, skipping")
            return

        logger.info(f"CompanionAgentProcessor: running graph for: {user_text[:120]}")

        initial_state: CompanionState = {
            "room_id": self._room_id,
            "messages": list(context.messages),
            "user_text": user_text,
            "openai_tools": self._tool_registry.from_tools_schema(
                context.tools if is_given(context.tools) else None
            ),
        }
        config = {"configurable": {"thread_id": f"{self._room_id}-{uuid.uuid4().hex}"}}

        streamed_text: list[str] = []
        final_state: CompanionState = {}

        try:
            await self.push_frame(LLMFullResponseStartFrame())

            async for mode, chunk in self._graph.astream(
                initial_state,
                config=config,
                stream_mode=["custom", "values"],
            ):
                if mode == "custom" and isinstance(chunk, dict) and chunk.get("type") == "token":
                    token = str(chunk.get("text", ""))
                    if token:
                        streamed_text.append(token)
                        await self.push_frame(LLMTextFrame(token))
                elif mode == "values" and isinstance(chunk, dict):
                    final_state = chunk

            final_response = final_state.get("final_response", "").strip()
            streamed = "".join(streamed_text).strip()

            if not streamed and final_response:
                await self.push_frame(LLMTextFrame(final_response))
            elif final_response and final_response != streamed:
                await self.push_frame(LLMTextFrame(final_response))

            if final_state.get("guardrail_ok", True):
                self._memory_store.store_turn(
                    self._room_id,
                    user_text=user_text,
                    assistant_text=final_response or streamed,
                    intent=final_state.get("intent", "general conversation"),
                    emotions=final_state.get("emotions", ["neutral"]),
                )
        except asyncio.CancelledError:
            logger.debug("CompanionAgentProcessor: graph run cancelled")
            raise
        except Exception as exc:
            logger.exception(f"CompanionAgentProcessor: graph run failed: {exc}")
            await self.push_frame(
                LLMTextFrame("Sorry, I had trouble thinking that through. Could you try again?")
            )
        finally:
            await self.push_frame(LLMFullResponseEndFrame())
            self._run_task = None


def _latest_user_text(context: LLMContext) -> str:
    for message in reversed(context.messages):
        if message.get("role") == "user":
            content = message.get("content", "")
            if isinstance(content, str):
                return content.strip()
    return ""
