"""The agent: one model with all the tools (from a ranked list of models in config), built with LangGraph.

  agent --(asks for a tool)--> tools --> agent --(plain reply)--> end
                                     +--(all saves went through)--> readback (spoken from code) --> end

The model itself decides whether a turn needs a tool; that choice is the intent check.
Memory: the chat history is kept per conversation (thread id). The model sees the last memory_messages chat
messages (shopkeeper's turns and kiro's replies), plus the tool calls and results between them; results from
earlier turns are cut down to their key facts.
Prompt: the system prompt from config, plus the shop's current item and customer names.
"""

import json
import os

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from agent.readback import read_back
from agent.tools import TOOLS
from store.records import shop_names
from voice.config import settings

load_dotenv()  # GROQ_API_KEY, SARVAM_API_KEY

SARVAM_CHAT_URL = "https://api.sarvam.ai/v1"  # Sarvam's chat API takes OpenAI-style requests


def chat_model(provider: str, name: str, retries: int):
    if provider == "groq":
        llm = ChatGroq(model=name, reasoning_effort=settings["agent_reasoning"], max_retries=retries)
    elif provider == "sarvam":
        llm = ChatOpenAI(model=name, base_url=SARVAM_CHAT_URL, api_key=os.environ["SARVAM_API_KEY"],
                         reasoning_effort=settings["agent_reasoning"], max_retries=retries)
    else:
        raise ValueError(f"unknown provider {provider} in agent_models")
    return llm.bind_tools(TOOLS)


# The models from config, best first, skipping any whose provider has no API key in .env. Each one except the last
# gets no retries, so a failure moves straight on to the next model with no wait.
KEYS = {"groq": "GROQ_API_KEY", "sarvam": "SARVAM_API_KEY"}
ranked = [m for m in settings["agent_models"] if os.environ.get(KEYS.get(m["provider"], ""))]
models = [chat_model(m["provider"], m["model"], retries=0 if i < len(ranked) - 1 else 2) for i, m in enumerate(ranked)]
model = (models[0].with_fallbacks(models[1:]) if len(models) > 1 else models[0]) if models else None
MAIN_MODEL = ranked[0]["model"] if ranked else None


def system_prompt() -> str:
    """Built every turn, so new items and customers show up straight away."""
    items, customers = shop_names()
    item_list = ", ".join(f"{i.name} ({i.name_en}, {i.unit})" for i in items)
    return f"{settings['system_prompt']}\n\nItems in the shop: {item_list}.\nCustomers: {', '.join(customers)}."


def is_chat(message) -> bool:
    """A shopkeeper turn or a kiro reply (not a tool call or tool result)."""
    return isinstance(message, HumanMessage) or (isinstance(message, AIMessage) and not message.tool_calls)


def recent(messages: list) -> list:
    """The last memory_messages chat messages with the tool calls between them, starting at a shopkeeper turn."""
    start, counted = len(messages) - 1, 0
    for i in range(len(messages) - 1, -1, -1):
        start = i
        counted += is_chat(messages[i])
        if counted >= settings["memory_messages"]:
            break
    while not isinstance(messages[start], HumanMessage):  # never start halfway through a turn
        start += 1
    kept = messages[start:]
    this_turn = max(i for i, m in enumerate(kept) if isinstance(m, HumanMessage))
    return [shrink(m) if i < this_turn and isinstance(m, ToolMessage) else m for i, m in enumerate(kept)]


# What an earlier turn's tool result keeps in memory (fewer tokens). Lookups are dropped: their numbers may be old.
KEEP = {"status", "reason", "name", "why", "next", "entry_id", "udhaar_entry_id", "type", "entry_type", "udhaar_kind",
        "item", "quantity", "unit", "total", "amount", "udhaar_amount", "payment_mode", "customer", "removed",
        "new_quantity", "new_amount", "new_price", "sale"}


def shrink(message: ToolMessage) -> ToolMessage:
    try:
        result = json.loads(message.content)
    except (TypeError, ValueError):
        return message
    if result.get("status") in ("ok", "not_found"):
        short = {"status": result["status"], "note": "earlier lookup; look up again for current numbers"}
    else:
        short = {k: v for k, v in result.items() if k in KEEP}
    return message.model_copy(update={"content": json.dumps(short, ensure_ascii=False)})


async def agent(state: MessagesState) -> dict:
    if model is None:
        raise RuntimeError("no agent model: add GROQ_API_KEY or SARVAM_API_KEY to .env")
    return {"messages": [await model.ainvoke([SystemMessage(system_prompt())] + recent(state["messages"]))]}


# Tools whose saved result kiro can read back from code, so the turn ends without a second model call.
# (add_customer / add_item aren't here: a save usually follows them in the same turn.)
READ_BACK_TOOLS = {"stock_in", "record_sale", "add_udhaar", "udhaar_paid", "update_price", "correct_entry"}


def readback_results(messages: list) -> list[dict] | None:
    """Everything saved this turn, if the turn can end with a read-back made in code: every tool result since the
    shopkeeper's message is a save that went through, and the model said nothing more is left to save.
    Otherwise None, and the turn goes back to the model."""
    last_call = next(m for m in reversed(messages) if isinstance(m, AIMessage) and m.tool_calls)
    if any(call["args"].get("more_to_save", True) for call in last_call.tool_calls):
        return None
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    results = []
    for message in messages[start + 1:]:
        if not isinstance(message, ToolMessage):
            continue
        try:
            result = json.loads(message.content)
        except (TypeError, ValueError):
            return None
        if message.name not in READ_BACK_TOOLS or result.get("status") != "saved":
            return None
        results.append(result)
    return results or None


def after_tools(state: MessagesState) -> str:
    return "readback" if readback_results(state["messages"]) else "agent"


async def readback(state: MessagesState) -> dict:
    return {"messages": [AIMessage(" ".join(read_back(r) for r in readback_results(state["messages"])))]}


builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(TOOLS))
builder.add_node("readback", readback)
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)  # tool calls go to "tools", a plain reply ends
builder.add_conditional_edges("tools", after_tools, ["readback", "agent"])  # saves went through: read back from code
builder.add_edge("readback", END)
graph = builder.compile(checkpointer=InMemorySaver())  # history lives in memory until the server restarts
