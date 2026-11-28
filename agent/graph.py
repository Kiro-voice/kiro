"""The agent: one Groq model with all the tools, built with LangGraph.

  agent --(asks for a tool)--> tools --> agent --(plain reply)--> end

The model itself decides whether a turn needs a tool; that choice is the intent check.
Memory: the chat history is kept per conversation (thread id). The model sees the last memory_messages chat
messages (shopkeeper's turns and kiro's replies), plus the tool calls and results between them.
Prompt: the system prompt from config, plus the shop's current item and customer names.
"""

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from agent.tools import TOOLS
from store.records import shop_names
from voice.config import settings

load_dotenv()  # GROQ_API_KEY

model = ChatGroq(
    model=settings["groq_llm_model"],
    reasoning_effort=settings["agent_reasoning"],
).bind_tools(TOOLS)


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
    return messages[start:]


async def agent(state: MessagesState) -> dict:
    return {"messages": [await model.ainvoke([SystemMessage(system_prompt())] + recent(state["messages"]))]}


builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(TOOLS))
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)  # tool calls go to "tools", a plain reply ends
builder.add_edge("tools", "agent")
graph = builder.compile(checkpointer=InMemorySaver())  # history lives in memory until the server restarts
