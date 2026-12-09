"""Replies to one finished turn, streaming everything out as events for the page.

  - The agent (agent/graph.py) starts on the turn's text; Sarvam's streaming voice connects meanwhile.
  - If the agent asks for a tool, or hasn't started its reply after instant_reply_after_seconds,
    an instant reply plays ("ठीक है, देख रहे हैं"). Otherwise kiro just speaks the agent's reply.
  - The reply text streams in; each finished sentence goes straight to Sarvam's voice. After a save, the read-back
    comes whole from code (agent/readback.py) instead of the model.
  - When the owner has chosen another language than Hindi (agent/language.py), report answers and general replies
    come from the model already in that language and stream as usual; each piece built in code (read-backs,
    confirmations, questions) is translated as it comes. A turn that changes the language is answered in the new one.
  - After an instant reply, the real reply's text and audio are held back until the instant phrase has
    finished plus instant_reply_gap_seconds, so the two never overlap. (Its audio is still made right away.)

Events: log, reply (text of one sentence; instant=True for an instant reply), tool (a tool call and its result),
        audio (raw 16-bit mono samples, base64, with sample_rate)
"""

import asyncio
import base64
import re
import time
import uuid

from langchain_core.messages import AIMessage, ToolMessage

from agent import instant, language
from agent import trace
from store import transactions
from agent.graph import graph
from voice.config import settings
from voice.tts import SPEECH_SAMPLE_RATE
from voice.tts_stream import speech_stream

SENTENCE_END = re.compile(r"[।!?]|\.(?!\d)")  # a full stop inside a number like 2.5 doesn't end a sentence


async def reply_to_turn(text: str, at: float, conversation: str, addressed: bool = True):
    """Yields events as they happen, for one turn. Turns with the same conversation id share chat history.
    addressed: "Kiro" was said or the talk key held; otherwise a turn meant for someone else gets no reply."""
    events = asyncio.Queue()
    replying = asyncio.create_task(TurnReply(text, at, conversation, events, addressed).run())
    while (event := await events.get()) is not None:
        yield event
    await replying  # raises if something failed


class TurnReply:
    def __init__(self, text: str, at: float, conversation: str, events: asyncio.Queue, addressed: bool = True):
        self.text, self.at, self.conversation, self.events, self.addressed = text, at, conversation, events, addressed
        self.turn_id = str(uuid.uuid4())
        self.language = language.current()  # what the agent's reply is translated into
        self.voice = self.language              # what's being spoken: changes in step with the reply's text
        self.start = time.time()
        self.instant_given = False
        self.reply_started = False   # first sentence of the agent's reply sent to the voice
        self.first_audio = False
        self.spoken = set()           # sentences already said this turn
        self.hold_until = 0.0         # the real reply waits until this time (set after an instant reply)

    async def run(self):
        chunks = asyncio.Queue()
        thinking = asyncio.create_task(self.think(chunks))
        timer = asyncio.create_task(self.instant_if_slow())
        try:
            async with speech_stream(self.on_audio, self.voice) as speech:  # connects while the agent thinks
                await self.log("voice", "streaming voice connected")
                sentence = ""
                while (chunk := await chunks.get()) is not None:
                    if isinstance(chunk, ToolMessage):
                        await self.log("tool", f"{chunk.name} returned “{chunk.content}”")
                        await self.events.put({"type": "tool", "at": self.at, "name": chunk.name,
                            "result": chunk.content, **chunk.additional_kwargs})
                        if chunk.name == "set_reply_language":  # what was said before stays in the old voice
                            if sentence.strip():
                                await self.speak(speech, sentence)
                            sentence, self.voice = "", self.language
                        continue
                    sentence += chunk.content
                    while match := SENTENCE_END.search(sentence):
                        await self.speak(speech, sentence[: match.end()])
                        sentence = sentence[match.end() :]
                if sentence.strip():
                    await self.speak(speech, sentence)
            await thinking  # raises if the agent failed
            transactions.mark_delivered(self.conversation, self.turn_id)
            await self.log("agent", "reply finished")
        finally:
            timer.cancel()
            thinking.cancel()
            await self.events.put(None)

    async def think(self, chunks: asyncio.Queue):
        """Runs the agent and passes on what it streams: reply text, tool requests, tool results."""
        try:
            trace.record(self.conversation, self.turn_id, {"type": "request", "text": self.text})
            stream = graph.astream(
                {"text": self.text, "addressed": self.addressed},
                {"configurable": {"thread_id": self.conversation, "turn": self.turn_id}, "recursion_limit": 64},
                stream_mode="custom",
            )
            said = False  # the graph streamed the reply in pieces; its final "answer" is then only for the trace
            async for event in stream:
                if event["type"] != "say_delta":  # one line per model token would flood the trace
                    trace.record(self.conversation, self.turn_id, event)
                if event["type"] == "tool":
                    await chunks.put(ToolMessage(event["result"], tool_call_id="display", name=event["name"],
                        additional_kwargs={"arguments": event.get("arguments", {}), "specialist": event.get("specialist")}))
                    if event["name"] == "set_reply_language":  # the rest of this reply is in the new language
                        self.language = language.current()
                elif event["type"] == "say_delta":  # a report answer, written by the model in the reply language
                    said = True
                    await chunks.put(AIMessage(event["text"]))
                elif event["type"] == "say":
                    said = True
                    native = event.get("native") and not language.hindi(event["text"])
                    text = event["text"] if native else await self.in_language(event["text"])
                    await chunks.put(AIMessage(text + " "))  # keeps one specialist's answer apart from the next
                elif event["type"] == "answer":
                    if not said and event["text"]:  # empty: the owner was talking to someone else
                        await chunks.put(AIMessage(await self.in_language(event["text"])))
                else:
                    await self.events.put({**event, "at": self.at})
                    if event["type"] == "usage":
                        await self.events.put({"type": "model", "at": self.at, "model": event["model"]})
        except Exception as error:
            trace.record(self.conversation, self.turn_id, {"type": "error", "message": str(error)})
            raise
        finally:
            await chunks.put(None)

    async def in_language(self, text: str) -> str:
        """Hindi built in code, in the owner's reply language."""
        if self.language == language.HINDI:
            return text
        translated = await language.translate(text, self.language)
        await self.log("language", f"{self.language}: “{translated}”" if translated != text
                       else f"{self.language}: translation failed or changed a number, spoken in Hindi")
        return translated

    async def speak(self, speech, sentence: str):
        sentence = sentence.strip()
        if not any(c.isalnum() for c in sentence):  # e.g. only an emoji: nothing to say, and Sarvam would refuse it
            return
        if sentence in self.spoken:  # the model repeated itself, or the backup model redid a failed reply
            await self.log("agent", f"skipped a repeated sentence: “{sentence}”")
            return
        self.spoken.add(sentence)
        if not self.reply_started:
            self.reply_started = True
            await self.log("agent", "reply started")
        await speech.say(sentence, self.voice)  # starts making the audio now, even if it has to wait to be sent
        await self.wait_for_gap()
        await self.events.put({"type": "reply", "at": self.at, "text": sentence})

    async def instant_if_slow(self):
        await asyncio.sleep(settings["instant_reply_after_seconds"])
        await self.give_instant(f"no reply after {settings['instant_reply_after_seconds']}s")

    async def give_instant(self, reason: str):
        if not settings["instant_replies_on"] or self.instant_given or self.reply_started:
            return
        self.instant_given = True
        phrase, pcm = instant.pick()
        await self.log("instant", f"“{phrase}”, because {reason}")
        await self.events.put({"type": "reply", "at": self.at, "text": phrase, "instant": True})
        await self.on_audio(pcm, instant=True)
        phrase_seconds = len(pcm) / 2 / SPEECH_SAMPLE_RATE  # 16-bit samples: 2 bytes each
        self.hold_until = time.time() + phrase_seconds + settings["instant_reply_gap_seconds"]
        await self.log("instant", f"phrase lasts {phrase_seconds:.1f}s; real reply held for at least "
                                  f"{phrase_seconds + settings['instant_reply_gap_seconds']:.1f}s from now")

    async def wait_for_gap(self):
        """After an instant reply, waits until the phrase has finished plus the gap."""
        delay = self.hold_until - time.time()
        if delay > 0:
            await asyncio.sleep(delay)

    async def on_audio(self, pcm: bytes, instant: bool = False):
        if not instant:
            await self.wait_for_gap()
        if not self.first_audio:
            self.first_audio = True
            await self.log("voice", "first audio ready")
        audio = base64.b64encode(pcm).decode()
        await self.events.put({"type": "audio", "audio": audio, "sample_rate": SPEECH_SAMPLE_RATE})

    async def log(self, stage: str, message: str):
        ms = round((time.time() - self.start) * 1000)
        await self.events.put({"type": "log", "at": self.at, "stage": stage, "message": f"{message} ({ms} ms after the turn ended)"})
