"""The agent: one Groq model with all the tools, built with LangGraph.

  agent --(asks for a tool)--> tools --> agent --(plain reply)--> end

The model itself decides whether a turn needs a tool; that choice is the intent check.
Memory: the chat history (turns, replies, tool calls) is kept per conversation, keyed by a thread id.
"""

from dotenv import load_dotenv
from langchain_core.messages import SystemMessage
from langchain_groq import ChatGroq
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from agent.tools import TOOLS
from voice.config import settings

load_dotenv()  # GROQ_API_KEY

model = ChatGroq(
    model=settings["groq_llm_model"],
    reasoning_effort=settings["agent_reasoning"],
).bind_tools(TOOLS)


async def agent(state: MessagesState) -> dict:
    return {"messages": [await model.ainvoke([SystemMessage(settings["system_prompt"])] + state["messages"])]}


builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(TOOLS))
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)  # tool calls go to "tools", a plain reply ends
builder.add_edge("tools", "agent")
graph = builder.compile(checkpointer=InMemorySaver())  # history lives in memory until the server restarts
