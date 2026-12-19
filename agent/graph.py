"""Prism -> scoped specialists -> sequential tools -> one spoken reply.

Only recent dialogue and saved receipts cross turns. Schemas and full lookup
results stay inside a specialist's current turn. Custom events expose routing,
usage and tools without speaking intermediate agent text.
"""

import json
import re
import time
from typing import TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from agent import context, language, router, specialists
from agent.readback import read_back
from agent.clarification import OUT_OF_SCOPE, QUESTIONS, blocked, memory_reply
from store.names import mentioned
from store.records import shop_names
from store import transactions
from voice.config import settings

ranked = specialists.ranked
MAIN_MODEL = specialists.MAIN_MODEL
READ_BACK_TOOLS = {"record_bill", "record_delivery", "add_udhaar", "udhaar_paid", "update_price", "correct_entry",
                   "correct_payment_mode", "record_expense"}
# Optional arguments the model sometimes fills with the string "null" instead of null
NULLABLE = {"record_bill": ("customer", "cash", "upi", "udhaar", "bill_total"), "udhaar_list": ("customer",), "check_stock": ("item",)}


def transaction_receipts(result):
    if result.get("status") != "saved":
        return []
    if "entries" in result:
        return [receipt for entry in result["entries"] for receipt in transaction_receipts(entry)]
    return [{key: value for key, value in result.items() if key not in {"alerts", "stock_now", "customer_owes_now"}}]


def say(before, after, native=False):
    """Send each new answer to the voice as soon as it's ready, not after every specialist has finished.
    native: the model wrote it in the owner's reply language; code-built text is Hindi and gets translated."""
    for text in after[len(before):]:
        get_stream_writer()({"type": "say", "text": text, "native": native})


# Without tools, a saved/noted claim or a number the owner didn't say would be invented: ask instead.
# "Save" is borrowed from English in every reply language, so its spelling in each script catches most claims.
CLAIMS = re.compile(r"सेव|लिख दिया|लिख ली|नोट कर|दर्ज कर|saved|noted|recorded|ಸೇವ್|সেভ|சேவ்|సేవ్|സേവ്|સેવ|ਸੇਵ|ସେଭ",
                    re.IGNORECASE)


def general_reply(text, owner_text):
    text = (text or "").strip()
    invented = set(re.findall(r"\d+", text)) - set(re.findall(r"\d+", owner_text))
    return QUESTIONS["other"] if not text or CLAIMS.search(text) or invented else text


def about(call):
    """What a tool call is about, in the owner's terms, so a question can name it ("2 कोका-कोला")."""
    args = call["args"]
    if args.get("items"):
        return " और ".join(f"{line['quantity']:g} {line.get('item', '')}" if line.get("quantity") is not None
                           else f"{line.get('rupees') or 0:g} रुपये का {line.get('item', '')}" for line in args["items"])
    if args.get("customer") and args.get("amount"):
        return f"{args['customer']} के {args['amount']:g} रुपये"
    return args.get("item") or args.get("customer") or args.get("name") or args.get("description") or ""


def already_saved(call, receipts):
    """The same sale, delivery or udhaar as an entry saved earlier in this turn: after "हाँ, और 1 <item> भी बिका",
    the model wrote the bill the yes had just saved a second time."""
    args = call["args"]
    for receipt in receipts:
        if receipt.get("type") in ("sale", "stock_in") and call["name"] in ("record_bill", "record_delivery"):
            if any((line.get("quantity") == receipt["quantity"] or
                    (line.get("rupees") is not None and line["rupees"] == receipt.get("total")))
                   and mentioned(line.get("item", ""), receipt["item"])
                   for line in args.get("items") or []):
                return True
        elif receipt.get("type") in ("udhaar_given", "udhaar_paid") and call["name"] in ("add_udhaar", "udhaar_paid"):
            if args.get("amount") == receipt["amount"] and mentioned(args.get("customer") or "", receipt["customer"]):
                return True
    return False


PAYMENT_REASONS = {"payment_method_omitted", "payment_evidence_missing", "payment_quote_mismatch", "several_unstated_amounts"}


def stuck_question(call, reason):
    """The question after the model repeats a rejected call: about that one entry, not "यह एंट्री"."""
    subject = about(call)
    if not subject:
        return "यह एंट्री अभी सेव नहीं हुई। इसे एक बार फिर बताइए।"
    if reason in PAYMENT_REASONS:
        return f"{subject} का भुगतान कैसे हुआ, नकद, यूपीआई या उधार, और कितना?"
    if reason == "customer_not_named":
        return f"{subject} किसके नाम लिखूँ?"
    return f"{subject} वाली एंट्री अभी सेव नहीं हुई। इसे एक बार फिर बताइए।"


WAITING = ("not_saved", "not_found", "clarification", "pending_confirmation")
OUTCOMES = ("saved", *WAITING)  # a write's final result this turn; anything else goes back to the model


def entry_reply(done, held, asks=()):
    """Short "saved" first, then a question for each entry still waiting. Questions a plain "हाँ" answers go
    last, so a yes always answers the last thing kiro asked. A question whose entry was replaced later in the
    turn (the same new item asked again with its quantity) is left out."""
    saved = [read_back(result) for result in done]
    live = transactions.still_waiting([ask["draft_id"] for ask in asks]) if asks else set()
    questions = [ask["question"] for ask in asks if ask["draft_id"] in live]
    return " ".join((["ठीक है,"] if saved else []) + list(dict.fromkeys(saved)) + list(dict.fromkeys(held)) + list(dict.fromkeys(questions)))


def control_answer(control):
    """The reply to a yes, no or undo handled by code, with the read-back of any bill that was waiting for a
    new item the yes just added."""
    return " ".join([read_back(control), *(read_back(result) for result in control.get("followups", []))])


def steer(call, result):
    """What the model reads back: a waiting entry shouldn't stop the request's other writes."""
    if result.get("status") in WAITING and call["args"].get("more_to_save"):
        return {**result, "next": "This entry now waits for the owner; the shop code asks them. Don't act on it yet. "
                                  "Make the request's other writes now."}
    return result


def looked_up(messages):
    return any(isinstance(message, ToolMessage) and json.loads(message.content).get("status") in ("ok", "not_in_list")
               for message in messages)


class State(TypedDict, total=False):
    text: str
    history: list[dict]
    routes: list[str]
    index: int
    messages: list
    answers: list[str]
    receipts: list[dict]
    completed: bool
    rounds: int
    results: dict
    pending: list[dict]
    source_text: str
    followup: bool
    controlled: bool
    addressed: bool
    silent: bool
    done: list[dict]
    held: list[str]
    asks: list[dict]
    confirmed: list[str]


async def triage(state: State, config):
    conversation, turn = config["configurable"]["thread_id"], config["configurable"]["turn"]
    addressed = state.get("addressed", True)
    history = context.recent(conversation)
    # One Prism call reads the turn: a request, an answer to kiro's question, a reply to an entry waiting for a yes,
    # undo, a bare "okay", or talk that isn't for kiro. It sees the recent talk kiro stayed quiet for too.
    start = time.perf_counter()
    selection = await router.route(state["text"], context.recent(conversation, overheard=True), addressed,
                                   transactions.waiting(conversation))
    kind = selection["turn"]

    def routed(**changes):
        get_stream_writer()({"type": "route", "model": settings["router_model"], **selection, **changes,
                             "addressed": addressed, "elapsed_ms": round((time.perf_counter() - start) * 1000)})

    quiet = {"history": history, "routes": [], "index": 0, "answers": [], "receipts": [], "pending": [],
             "controlled": True, "silent": True, "source_text": state["text"]}
    # Talk with someone else, or chat about something unrelated without saying "Kiro": no reply
    if kind == "not_for_kiro" or selection["off_topic"] and not addressed and kind == "request":
        routed(not_for_kiro=True)
        return quiet
    if kind == "acknowledge":
        routed()
        get_stream_writer()({"type": "transaction", "result": {"status": "acknowledged", "reason": "nothing_to_answer"}})
        return quiet
    if kind == "undo":
        control = transactions.undo(conversation)
    elif kind in ("yes", "yes_and_more", "no", "wait", "repeat", "unclear"):  # unclear: read out again
        control = transactions.respond(conversation, turn, {"yes_and_more": "yes", "unclear": "repeat"}.get(kind, kind))
    else:  # something new: entries waiting for a yes are read out again before a later yes counts
        control = transactions.respond(conversation, turn, "set_aside")
    before, receipts = [], []
    if kind == "yes_and_more" and control is not None and control.get("status") == "saved":
        # "हाँ सेव करो और 2 मैगी भी लिखो": the yes is saved now, and the rest goes on to the specialists
        get_stream_writer()({"type": "transaction", "result": control})
        before = [control_answer(control)]
        receipts = [receipt for result in [control, *control.get("followups", [])] for receipt in transaction_receipts(result)]
        say([], before)
        control = None
    if control is not None:
        routed()
        get_stream_writer()({"type": "transaction", "result": control})
        # Questions from the last reply that weren't about a read-back are asked again once the yes/no is handled.
        carried = [proposal for proposal in (history[-1].get("pending", []) if history else [])
                   if proposal["result"].get("status") != "pending_confirmation" and proposal["result"].get("question")]
        if control.get("status") not in ("saved", "deferred") or control.get("next"):
            carried = []
        reply = " ".join([control_answer(control), *dict.fromkeys(proposal["result"]["question"] for proposal in carried)])
        # a bill proposed again after its new item was added may still ask something (how many were in stock):
        # its answer goes to sales with this bill (its question is already in control_answer)
        carried += [{"specialist": "sales", "tool": "record_bill", "arguments": result["bill"], "result": result}
                    for result in control.get("followups", []) if result.get("status") == "not_saved"]
        say([], [reply])
        return {"history": history, "routes": [], "index": 0, "answers": [reply],
                "receipts": [receipt for result in [control, *control.get("followups", [])] for receipt in transaction_receipts(result)],
                "pending": carried, "controlled": True,
                # the answer to a carried question still needs the request it came from (e.g. the customer's name)
                "source_text": f"{history[-1]['source_text']}\n{state['text']}" if carried else state["text"]}
    followup = selection["followup"] and bool(history)
    if followup:
        pending = history[-1].get("pending", [])
        # an item missing from a sale is added by inventory before sales writes the bill again
        new_item = ["inventory"] if any(proposal["result"].get("reason") == "unknown_item" for proposal in pending) else []
        pending_routes = list(dict.fromkeys(new_item + [proposal["specialist"] for proposal in pending]))
        if pending_routes:
            selection = {**selection, "prism_specialists": selection["specialists"],
                         "specialists": pending_routes, "resumed": True}
    routed(followup=followup)
    if selection["off_topic"] and not followup and not before:
        say([], [OUT_OF_SCOPE])
        return {"history": history, "routes": [], "index": 0, "answers": [OUT_OF_SCOPE], "receipts": [], "pending": [],
                "controlled": True, "source_text": state["text"]}
    source = f"{history[-1]['source_text']}\n{state['text']}" if followup else state["text"]
    return {"history": history, "routes": selection["specialists"], "index": 0, "messages": [], "confirmed": before,
            "answers": before, "receipts": receipts, "rounds": 0, "results": {}, "completed": False,
            "pending": [], "source_text": source, "followup": followup, "controlled": False, "done": [], "held": [], "asks": []}


def prior_messages(history, specialist_name, followup=False):
    messages = []
    for index, turn in enumerate(history):
        if specialist_name == "memory" and "memory" not in turn["specialists"]:
            continue
        messages += [HumanMessage(turn["user"]), AIMessage(turn["assistant"])]
        if turn["receipts"] and specialist_name != "memory":
            messages.append(SystemMessage("Earlier saved receipts for corrections only; look up current balances again: "
                                          + json.dumps(turn["receipts"], ensure_ascii=False)))
        # Only when the owner answers kiro's last question: in a new request, models redid them as new entries.
        answering = followup and index == len(history) - 1
        pending = [proposal for proposal in turn.get("pending", []) if answering
                   and (specialist_name != "memory" or proposal["specialist"] == "memory")]
        if pending:
            messages.append(SystemMessage("Earlier uncommitted proposals; keep their names and values unless the owner corrects them. "
                "They require the owner's answer, not just another turn: " + json.dumps(pending, ensure_ascii=False)))
    return messages


async def specialist(state: State):
    name = state["routes"][state["index"]]
    messages = state["messages"]
    if not messages:
        messages = [SystemMessage(specialists.prompt(name, state["text"])), *prior_messages(state["history"], name, state.get("followup", False))]
        if state["index"]:
            if name == "memory":
                messages.append(SystemMessage("Completed specialists: " + ", ".join(state["routes"][:state["index"]])
                    + ". Their ledger activities must not be copied into memory. Extract only the requested lasting fact or deferred task."))
            else:
                messages.append(SystemMessage("Other specialists already handled their parts of this same request. "
                    "Do not repeat, ask about or act on their tasks. Their responses: "
                    + json.dumps(state["answers"], ensure_ascii=False)))
        if state.get("confirmed"):
            question = state["history"][-1]["assistant"] if state["history"] else ""
            messages.append(SystemMessage(f"The owner's message starts with a yes to kiro's question “{question}”, and "
                "the shop code has already saved that. Make only the new writes in the rest of the message."))
        messages.append(HumanMessage(state["text"]))
        get_stream_writer()({"type": "specialist", "name": name,
                             "tools": [tool.name for tool in specialists.GROUPS[name]]})
    retry = bool(messages and isinstance(messages[-1], ToolMessage) and json.loads(messages[-1].content).get("status") == "invalid_tool_call")
    options = {"tool_choice": "required"} if name != "general" and (state["rounds"] == 0 or retry) else {}
    # Only a reports answer after a lookup is spoken as the model wrote it; stream its words straight to the voice.
    # In another reply language it comes whole (it takes ~0.2 s), so a Hindi answer can still be caught and translated.
    streaming = name == "reports" and looked_up(messages) and language.current() == language.HINDI
    if streaming:
        response = None
        async for chunk in specialists.model(name).astream(messages, **options):
            response = chunk if response is None else response + chunk
            if chunk.content:
                get_stream_writer()({"type": "say_delta", "text": chunk.content})
    else:
        response = await specialists.model(name).ainvoke(messages, **options)
    get_stream_writer()({"type": "model_response", "specialist": name,
                         "text": response.content, "tool_calls": response.tool_calls,
                         "invalid_tool_calls": response.invalid_tool_calls})
    usage = response.usage_metadata or {}
    get_stream_writer()({"type": "usage", "specialist": name,
        "model": response.response_metadata.get("model_name", MAIN_MODEL),
        "input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0)})
    answers = state["answers"]
    native = False  # only report answers and general replies are written by the model in the reply language
    if not response.tool_calls:
        if name in ("sales", "inventory"):
            text = entry_reply(state.get("done", []), state.get("held", []), state.get("asks", []))
            # a question such as an item's price can reach them; the answer after a lookup is fine to speak
            if not text and looked_up(messages) and response.content.strip() and not CLAIMS.search(response.content):
                text = response.content.strip()
            text = text or QUESTIONS["other"]
        elif name == "general":
            text = general_reply(response.content, state["text"])
            native = text != QUESTIONS["other"]
        elif name == "memory":
            last = next((json.loads(message.content) for message in reversed(messages) if isinstance(message, ToolMessage)), {})
            text = memory_reply(last)
        else:
            native = looked_up(messages)
            text = response.content if native else QUESTIONS["other"]
        answers = [*answers, text]
        if not streaming:
            say(state["answers"], answers, native)
    return {"messages": [*messages, response], "answers": answers, "completed": not response.tool_calls}


async def tools(state: State, config):
    name = state["routes"][state["index"]]
    allowed = {tool.name: tool for tool in specialists.GROUPS[name]}
    messages = state["messages"].copy()
    receipts = state["receipts"].copy()
    cached = state["results"].copy()
    pending = state["pending"].copy()
    batch = []
    tool_config = {**config, "configurable": {**config["configurable"], "owner_text": state["text"],
                                             "source_text": state["source_text"]}}
    calls = messages[-1].tool_calls
    multiple_bills = {"record_delivery"} if len({json.dumps(call["args"], sort_keys=True)
                                                 for call in calls if call["name"] == "record_delivery"}) > 1 else set()
    # Several bills are fine when paid differently (Coca-Cola cash, Bisleri udhaar). Two with the same buyer and
    # payment methods are one bill split up, which would dodge the long-bill confirmation.
    bills = [json.dumps([call["args"].get("customer"), sorted(payment.get("method", "") for payment in call["args"].get("payments") or [])])
             for call in calls if call["name"] == "record_bill"]
    if len(bills) != len(set(bills)):
        multiple_bills.add("record_bill")
    for call in calls:
        arguments = call["args"].copy()
        for field in NULLABLE.get(call["name"], ()):
            if isinstance(arguments.get(field), str) and arguments[field].strip().casefold() in ("null", "none", ""):
                arguments[field] = None
        args = {key: value for key, value in arguments.items() if key != "more_to_save"}
        key = json.dumps([call["name"], args], sort_keys=True, ensure_ascii=False)
        wrong_correction = (call["name"] == "correct_entry" and (
            (name == "inventory" and not str(args.get("entry_id", "")).startswith("stock-")) or
            (name == "sales" and not str(args.get("entry_id", "")).startswith(("sale-", "udhaar-", "expense-")))))
        recent_ids = {receipt.get("entry_id") for receipt in state["receipts"]}
        recent_ids.update(receipt.get("entry_id") for turn in state["history"] for receipt in turn["receipts"])
        unknown_correction = call["name"] in ("correct_entry", "correct_payment_mode") and args.get("entry_id") not in recent_ids
        if call["name"] not in allowed or wrong_correction:
            result = {"status": "not_saved", "reason": "Tool not available to this specialist"}
        elif state.get("confirmed") and already_saved(call, receipts):
            result = {"status": "invalid_tool_call", "reason": "already_saved",
                      "next": "The owner's yes at the start of this message already saved this entry. Make only the "
                              "message's new writes; if there are none, you are done."}
        elif call["name"] in multiple_bills:
            result = {"status": "invalid_tool_call", "reason": "multiple_partial_bills",
                      "next": "Put all items with the same buyer and the same payment in one call."}
        elif unknown_correction:
            result = {"status": "not_saved", "reason": "Correction target is not a recent saved receipt",
                      "next": "Ask which recent entry the owner means; do not invent an entry ID."}
        elif call["name"] in ("record_bill", "add_udhaar", "udhaar_paid") and args.get("customer") \
                and not mentioned(state["source_text"], args["customer"]):
            # The model's mistake, not a question for the owner: it borrowed a name the owner didn't say.
            named = [customer for customer in shop_names()[1] if mentioned(state["source_text"], customer)]
            if named:  # e.g. the model wrote "रamesh" for रमेश when the owner said it in Kannada
                fix = f"The owner named {' or '.join(named)}: use that name exactly as written here."
            elif call["name"] == "record_bill":
                fix = "Call record_bill again with customer=null; a customer is only needed for udhaar."
            else:
                fix = "If the owner named nobody, ask_clarification with reason customer."
            result = {"status": "invalid_tool_call", "reason": "customer_not_named",
                      "next": f"{args['customer']} was not named by the owner in this request. {fix}"}
        elif key in cached and cached[key].get("status") == "invalid_tool_call":
            # Same rejected call again: stop instead of spending the remaining rounds on it.
            result = {"status": "not_saved", "reason": "repeated_invalid_call",
                      "question": stuck_question(call, cached[key].get("reason"))}
        elif key in cached:
            result = cached[key]
        else:
            try:
                raw = await allowed[call["name"]].ainvoke(arguments, config=tool_config)
                result = json.loads(raw)
            except (ValueError, OSError) as error:
                result = {"status": "not_saved", "reason": str(error)}
            if result.get("status") in ("saved", "pending_confirmation", "invalid_tool_call"):
                cached[key] = result
                if result.get("status") == "saved" and result.get("type") != "memory":
                    receipts.extend(transaction_receipts(result))
        message = ToolMessage(json.dumps(steer(call, result), ensure_ascii=False), tool_call_id=call["id"], name=call["name"])
        messages.append(message)
        batch.append((call, result))
        if result.get("status") in ("not_saved", "pending_confirmation"):
            pending.append({"specialist": name, "tool": call["name"], "arguments": arguments, "result": result})
        get_stream_writer()({"type": "tool", "name": call["name"], "arguments": arguments,
                             "result": message.content, "specialist": name})
    # A stuck entry waits for the owner while the clear ones are still saved: its question is held and spoken
    # after the saved entries, once the specialist has made every write of the request.
    done = [*state.get("done", []), *(result for call, result in batch
                                      if result.get("status") == "saved" and call["name"] in READ_BACK_TOOLS)]
    held = [*state.get("held", []), *(result["question"] if result.get("status") == "clarification" else blocked(result, about(call))
                                      for call, result in batch if result.get("status") in WAITING and result.get("status") != "pending_confirmation")]
    asks = [*state.get("asks", []), *({"draft_id": result["draft_id"], "question": result["question"]}
                                       for _, result in batch if result.get("status") == "pending_confirmation")]
    more = bool(batch) and batch[-1][0]["args"].get("more_to_save", False)
    rounds = state["rounds"] + 1
    answers = state["answers"]
    completed = True
    if all(call["name"] == "not_my_task" for call, _ in batch):
        if done or held or asks:
            answers = [*answers, entry_reply(done, held, asks)]
    elif all(call["name"] in {tool.name for tool in specialists.MEMORY_TOOLS}
             and result.get("status") in ("saved", "already_exists") for call, result in batch):
        answers = [*answers, " ".join(memory_reply(result) for _, result in batch)]
    elif all(call["name"] in ("udhaar_list", "customer_statement") and result.get("status") == "ok" for call, result in batch):
        replies = []
        for _, result in batch:
            if result.get("customer"):
                replies.append(f"रिकॉर्ड के मुताबिक {result['customer']} का बकाया {result.get('owes', result.get('balance'))} रुपये है।")
            else:
                replies.append(f"कुल बकाया {result['total']} रुपये है। " + " ".join(f"{entry['customer']} के {entry['owes']} रुपये।" for entry in result['pending'][:3]))
        answers = [*answers, " ".join(replies)]
    elif all(result.get("status") in OUTCOMES for _, result in batch) and not more:
        answers = [*answers, entry_reply(done, held, asks)]
    elif rounds >= settings["agent_max_tool_rounds"]:
        unclear = " और ".join(dict.fromkeys(filter(None, (about(call) for call, result in batch if result.get("status") not in OUTCOMES))))
        answers = [*answers, " ".join(filter(None, [entry_reply(done, held, asks),
                   f"{unclear} वाली बात मुझे साफ़ नहीं हुई, इसे एक बार फिर बताइए।" if unclear else "यह बात मुझे साफ़ नहीं हुई, एक बार फिर बताइए।"]))]
    else:
        completed = False  # the model fixes a rejected call, uses a lookup, or makes the request's other writes
    say(state["answers"], answers)
    return {"messages": messages, "receipts": receipts, "results": cached, "done": done, "held": held, "asks": asks,
            "answers": answers, "completed": completed, "rounds": rounds, "pending": pending}


def advance(state: State):
    return {"index": state["index"] + 1, "messages": [], "rounds": 0, "done": [], "held": [], "asks": []}


def finish(state: State, config):
    # Without "Kiro" or the talk key, a sentence every specialist passed on wasn't for kiro: no "please say it clearly"
    if state.get("silent") or not state["answers"] and not state.get("addressed", True):
        context.overhear(config["configurable"]["thread_id"], state["text"])  # the router still sees it next turn
        get_stream_writer()({"type": "answer", "text": ""})
        return
    if not state["answers"]:
        say([], [QUESTIONS["other"]])
    text = " ".join(dict.fromkeys(state["answers"])) or QUESTIONS["other"]
    context.remember(config["configurable"]["thread_id"], state["text"], text, state["routes"], state["receipts"],
                     state["pending"], state["source_text"])
    get_stream_writer()({"type": "answer", "text": text})


builder = StateGraph(State)
builder.add_node("route", triage)
builder.add_node("specialist", specialist)
builder.add_node("tools", tools)
builder.add_node("advance", advance)
builder.add_node("finish", finish)
builder.add_edge(START, "route")
builder.add_conditional_edges("route", lambda state: "finish" if state.get("controlled") else "specialist")
builder.add_conditional_edges("specialist", lambda state: "advance" if state["completed"] else "tools")
builder.add_conditional_edges("tools", lambda state: "advance" if state["completed"] else "specialist")
builder.add_conditional_edges("advance", lambda state: "specialist" if state["index"] < len(state["routes"]) else "finish")
builder.add_edge("finish", END)
graph = builder.compile()
