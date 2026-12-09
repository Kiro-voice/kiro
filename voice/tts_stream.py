"""Streaming text to speech with Sarvam: send text a sentence at a time, audio comes back in chunks as it's made.

Audio chunks are raw 16-bit mono samples at SPEECH_SAMPLE_RATE.

    async with speech_stream(on_audio, "hi-IN") as speech:
        await speech.say("पहला वाक्य।", "hi-IN")   # on_audio gets its chunks while we carry on
        await speech.say("दूसरा वाक्य।", "hi-IN")
    # leaving the block waits until every sentence has been spoken
"""

import asyncio
import base64
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from sarvamai import AsyncSarvamAI

from voice.tts import LANGUAGE, MODEL, SPEAKER, SPEECH_SAMPLE_RATE

load_dotenv()
client = AsyncSarvamAI(api_subscription_key=os.environ.get("SARVAM_API_KEY", ""))  # no key: voice stays off (server.py)


class SpeechStream:
    def __init__(self, socket):
        self.socket = socket
        self.sent = 0                     # sentences sent to Sarvam
        self.spoken = 0                   # sentences whose audio has fully arrived
        self.progress = asyncio.Event()   # set each time a sentence finishes
        self.language = None

    async def use(self, language: str):
        await self.socket.configure(
            target_language_code=language,
            speaker=SPEAKER,
            output_audio_codec="linear16",
            speech_sample_rate=SPEECH_SAMPLE_RATE,
        )
        self.language = language

    async def say(self, sentence: str, language: str):
        """Sends one sentence; Sarvam starts speaking it right away."""
        if language != self.language:  # the owner changed kiro's language during this reply
            await self.use(language)
        await self.socket.convert(sentence)
        await self.socket.flush()
        self.sent += 1

    async def listen(self, on_audio):
        """Runs alongside say(): hands each audio chunk to on_audio as soon as it arrives."""
        async for message in self.socket:
            if message.type == "audio":
                await on_audio(base64.b64decode(message.data.audio))
            elif message.type == "event":  # Sarvam sends one "final" event after each sentence's audio
                self.spoken += 1
                self.progress.set()
            elif message.type == "error":
                raise RuntimeError(f"Sarvam streaming voice error: {message.data}")

    async def finish(self, listener: asyncio.Task):
        """Waits until every sentence sent has been spoken."""
        while self.spoken < self.sent:
            self.progress.clear()
            waiting = asyncio.create_task(self.progress.wait())
            await asyncio.wait([listener, waiting], return_when=asyncio.FIRST_COMPLETED)
            waiting.cancel()
            if listener.done():
                listener.result()  # raises if the connection failed
                return


@asynccontextmanager
async def speech_stream(on_audio, language: str = LANGUAGE):
    """Opens a streaming connection to Sarvam's voice for one reply, in language (e.g. "kn-IN").
    Kiro's Hindi voice speaks the other languages too, so she sounds the same in all of them."""
    async with client.text_to_speech_streaming.connect(model=MODEL, send_completion_event="true") as socket:
        speech = SpeechStream(socket)
        await speech.use(language)
        listener = asyncio.create_task(speech.listen(on_audio))
        try:
            yield speech
            await speech.finish(listener)
        finally:
            listener.cancel()
