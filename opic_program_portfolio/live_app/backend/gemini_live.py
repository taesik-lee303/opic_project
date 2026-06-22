from __future__ import annotations

import asyncio
import base64
import os
from typing import Awaitable, Callable

from google import genai
from google.genai import types


PROJECT_ID = os.getenv("GCP_PROJECT_ID", "gen-lang-client-0634775384")
LOCATION = os.getenv("GCP_LOCATION", "us-central1")
MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-live-2.5-flash-native-audio")
VOICE_NAME = os.getenv("GEMINI_VOICE_NAME", "Aoede")

credentials_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
if credentials_path and not os.path.exists(credentials_path):
    print(f"[auth] GOOGLE_APPLICATION_CREDENTIALS not found, falling back to ADC: {credentials_path}", flush=True)
    os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
if "GOOGLE_APPLICATION_CREDENTIALS" not in os.environ:
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    candidate = os.path.join(root, "gcp_service_account_key.json")
    if os.path.exists(candidate):
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = candidate


EventSink = Callable[[dict | bytes], Awaitable[None]]


def base_instructions() -> str:
    return """You are Eva, an OPIc mock-test examiner and real-time rescue coach.

Primary mode:
- Ask the current OPIc question exactly when instructed.
- Listen while the learner answers.
- Do not interrupt normal speech.

Rescue mode:
- If the server tells you the learner is stuck, give a very short rescue hint.
- Never give a full answer.
- Give 1 or 2 immediately speakable English lines and 1 short Korean cue.
- Use simple, reusable OPIc chunks.
- Keep spoken output under 8 seconds.
"""


class GeminiLiveBridge:
    def __init__(self, event_sink: EventSink):
        self._client = genai.Client(vertexai=True, project=PROJECT_ID, location=LOCATION)
        self._event_sink = event_sink
        self._session = None
        self._session_cm = None
        self._receive_task: asyncio.Task | None = None
        self._closed = False

    async def __aenter__(self):
        await self._connect()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self._disconnect(exc_type, exc, tb)

    async def restart(self):
        await self._disconnect(None, None, None)
        await self._connect()

    async def _connect(self):
        self._closed = False
        config = types.LiveConnectConfig(
            response_modalities=["audio"],
            input_audio_transcription=types.AudioTranscriptionConfig(language_codes=["en-US"]),
            output_audio_transcription=types.AudioTranscriptionConfig(language_codes=["en-US"]),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(disabled=True),
                activity_handling=types.ActivityHandling.NO_INTERRUPTION,
            ),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE_NAME)
                )
            ),
            system_instruction=base_instructions(),
        )
        self._session_cm = self._client.aio.live.connect(model=MODEL, config=config)
        self._session = await self._session_cm.__aenter__()
        self._receive_task = asyncio.create_task(self._receive_loop())
        await self._event_sink({"type": "live_ready", "model": MODEL})

    async def _disconnect(self, exc_type, exc, tb):
        self._closed = True
        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass
        self._receive_task = None
        if self._session_cm:
            await self._session_cm.__aexit__(exc_type, exc, tb)
        self._session_cm = None
        self._session = None

    async def send_audio(self, pcm16_16k: bytes):
        if not self._session or self._closed:
            return
        await self._session.send_realtime_input(
            audio=types.Blob(data=pcm16_16k, mime_type="audio/pcm;rate=16000")
        )

    async def start_audio_activity(self):
        if not self._session or self._closed:
            return
        await self._session.send_realtime_input(activity_start=types.ActivityStart())

    async def end_audio_activity(self):
        if not self._session or self._closed:
            return
        await self._session.send_realtime_input(activity_end=types.ActivityEnd())

    async def end_audio_turn(self):
        if not self._session or self._closed:
            return
        await self._session.send_realtime_input(audio_stream_end=True)

    async def ask_question(self, question: str, topic: str, question_type: str, context_text: str):
        if not self._session:
            return
        prompt = f"""Read this OPIc question exactly once, naturally and clearly.

Question: {question}
Topic: {topic}
Question Type: {question_type}

After reading it, stay silent and listen to the learner.

Available coaching context for later rescue:
{context_text[:3500]}
"""
        await self._session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text=prompt)]),
            turn_complete=True,
        )

    async def rescue(self, question: str, topic: str, question_type: str, transcript: str, context_text: str):
        if not self._session:
            return
        prompt = f"""The learner is stuck during this OPIc answer. Give a short rescue hint now.

Question: {question}
Topic: {topic}
Question Type: {question_type}
Partial transcript:
{transcript[-1200:]}

Use this saved learning context if useful:
{context_text[:3500]}

Output format:
Try saying: <one short English sentence>
Then add: <one connector/chunk>
Korean cue: <one short Korean cue>
"""
        await self._session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text=prompt)]),
            turn_complete=True,
        )

    async def _receive_loop(self):
        try:
            async for message in self._session.receive():
                await self._handle_message(message)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            await self._event_sink({"type": "live_error", "message": str(exc)})

    async def _handle_message(self, message):
        server_content = getattr(message, "server_content", None)
        if not server_content:
            return

        if getattr(server_content, "interrupted", False):
            await self._event_sink({"type": "interrupted"})
            return

        input_transcription = getattr(server_content, "input_transcription", None)
        if input_transcription and getattr(input_transcription, "text", None):
            await self._event_sink({"type": "input_transcript", "text": input_transcription.text})

        output_transcription = getattr(server_content, "output_transcription", None)
        if output_transcription and getattr(output_transcription, "text", None):
            await self._event_sink({"type": "output_transcript", "text": output_transcription.text})

        model_turn = getattr(server_content, "model_turn", None)
        parts = getattr(model_turn, "parts", None) if model_turn else None
        if parts:
            for part in parts:
                text = getattr(part, "text", None)
                if text:
                    await self._event_sink({"type": "model_text", "text": text})
                inline_data = getattr(part, "inline_data", None)
                if inline_data and getattr(inline_data, "data", None):
                    await self._event_sink(bytes(inline_data.data))

        if getattr(server_content, "turn_complete", False):
            await self._event_sink({"type": "turn_complete"})


def encode_audio_for_json(pcm24: bytes) -> str:
    return base64.b64encode(pcm24).decode("ascii")
