from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from agent.llm_client import OpenRouterClient
from agent.memory.store import InMemoryMemoryStore
from agent.nodes.guardrail import guardrail_node
from agent.nodes.intent_emotion import analyze_intent_emotion_node
from agent.nodes.memory import retrieve_memory_node
from agent.nodes.planner import plan_node
from agent.nodes.response import generate_response_node
from agent.state import CompanionState
from agent.tools import ToolRegistry


def build_companion_graph(
    *,
    llm_client: OpenRouterClient,
    memory_store: InMemoryMemoryStore,
    tool_registry: ToolRegistry,
):
    async def analyze_intent_emotion(state: CompanionState) -> dict:
        return await analyze_intent_emotion_node(state, llm_client=llm_client)

    async def retrieve_memory(state: CompanionState) -> dict:
        return await retrieve_memory_node(state, memory_store=memory_store)

    async def plan(state: CompanionState) -> dict:
        return await plan_node(state, llm_client=llm_client)

    async def generate_response(state: CompanionState) -> dict:
        return await generate_response_node(
            state,
            llm_client=llm_client,
            tool_registry=tool_registry,
        )

    async def guardrail(state: CompanionState) -> dict:
        return await guardrail_node(state, llm_client=llm_client)

    builder = StateGraph(CompanionState)
    builder.add_node("analyze_intent_emotion", analyze_intent_emotion)
    builder.add_node("retrieve_memory", retrieve_memory)
    builder.add_node("plan", plan)
    builder.add_node("generate_response", generate_response)
    builder.add_node("guardrail", guardrail)

    builder.add_edge(START, "analyze_intent_emotion")
    builder.add_edge("analyze_intent_emotion", "retrieve_memory")
    builder.add_edge("retrieve_memory", "plan")
    builder.add_edge("plan", "generate_response")
    builder.add_edge("generate_response", "guardrail")
    builder.add_edge("guardrail", END)

    return builder.compile()
