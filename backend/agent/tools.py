from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, cast

from pipecat.adapters.schemas.direct_function import DirectFunctionWrapper
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.services.llm_service import FunctionCallParams


ToolHandler = Callable[[FunctionCallParams], Awaitable[None]]


class ToolRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, ToolHandler] = {}

    def register_direct_function(
        self,
        handler: ToolHandler,
        *,
        cancel_on_interruption: bool = True,
        timeout_secs: float | None = None,
    ) -> None:
        wrapper = DirectFunctionWrapper(handler)
        self._handlers[wrapper.name] = handler

    def from_tools_schema(self, tools: ToolsSchema | None) -> list[dict[str, Any]]:
        if tools is None:
            return []

        openai_tools: list[dict[str, Any]] = []
        for schema in tools.standard_tools:
            openai_tools.append(_schema_to_openai_tool(schema))
        return openai_tools

    async def execute(self, name: str, arguments_json: str) -> str:
        handler = self._handlers.get(name)
        if handler is None:
            return json.dumps({"error": f"Unknown tool: {name}"})

        try:
            arguments = json.loads(arguments_json or "{}")
        except json.JSONDecodeError:
            arguments = {}

        result: dict[str, Any] = {}

        async def result_callback(value: Any, *, properties: Any = None) -> None:
            result["value"] = value

        params = FunctionCallParams(
            function_name=name,
            tool_call_id="companion-tool",
            arguments=arguments,
            llm=cast(Any, None),
            pipeline_worker=cast(Any, None),
            context=cast(Any, None),
            result_callback=result_callback,
        )
        await handler(params)
        if "value" not in result:
            return json.dumps({"status": "ok"})
        return json.dumps(result["value"]) if not isinstance(result["value"], str) else result["value"]


def _schema_to_openai_tool(schema: FunctionSchema) -> dict[str, Any]:
    payload = schema.to_default_dict()
    return {
        "type": "function",
        "function": {
            "name": payload["name"],
            "description": payload["description"],
            "parameters": payload["parameters"],
        },
    }
