# impl/api/workshop_api.py — Workshop REST API
#
# Adds routes to the existing aiohttp app (same port 8080).
# Students call these endpoints to interact with Max.
#
# Endpoints:
#   GET  /api/health          → {"status": "ok", ...}
#   POST /api/chat            → text in, Max replies via LLM + TTS
#   POST /api/speak           → text in, Max says it through the speaker
#   POST /api/enroll          → multipart: name + audio → voice profile
#   POST /api/voice           → multipart: audio → transcription + reply + speaker
#   GET  /api/profiles        → list enrolled voice profiles
#
# Workshop challenge flow:
#   1. Student POSTs audio samples to /api/enroll (need 5+ for good accuracy)
#   2. Student builds an app that POSTs audio to /api/voice
#   3. Max identifies them by voice → says their name out loud on the Pi speaker
#   4. First person whose app gets Max to say their name wins

from __future__ import annotations

import asyncio
import json as _json
import os
import tempfile
import time
from typing import TYPE_CHECKING

from aiohttp import web

from interfaces.gate import IGate, Identity

if TYPE_CHECKING:
    from impl.speaker.mfcc_id import MFCCSpeakerID
    from interfaces.llm        import ILLM
    from interfaces.tts        import ITTS
    from interfaces.transcriber import ITranscriber
    from interfaces.event_bus   import IEventBus

# System prompt injection for recognition moment
_RECOGNIZED_PROMPT = (
    'The person talking is {name} — you just recognized their voice. '
    'React to this. Maybe celebrate, tease them, or act impressed. '
    'Say their name. Keep it to 1-2 sentences. Speak naturally.'
)
_UNRECOGNIZED_PROMPT = (
    'You do NOT recognize this voice — they haven\'t enrolled yet. '
    'Tell them you don\'t know who they are. Maybe challenge them to enroll. '
    'Keep it short, 1-2 sentences.'
)


class WorkshopAPI:
    """
    REST API for the Max workshop challenge.
    Call setup(app) to register routes on an existing aiohttp.web.Application.
    """

    def __init__(
        self,
        llm:        "ILLM",
        tts:        "ITTS",
        transcriber: "ITranscriber",
        speaker_id: "MFCCSpeakerID",
        events:     "IEventBus",
        brain_state: dict,    # mutable dict {"state": "LISTENING"} updated by brain
        mqtt=None,            # MQTTEventBus for relaying speak to Pi
        gate: "IGate | None" = None,
        gate_config: dict | None = None,
    ):
        self._llm         = llm
        self._tts         = tts
        self._transcriber = transcriber
        self._spk         = speaker_id
        self._events      = events
        self._state       = brain_state
        self._mqtt        = mqtt
        self._gate        = gate
        self._tokens      = (gate_config or {}).get("api_tokens", {})

    def _relay_speak(self, text: str, lang: str) -> None:
        """Publish speak command via MQTT so the Pi plays it on the BT speaker."""
        if self._mqtt:
            try:
                payload = _json.dumps({"text": text, "lang": lang})
                self._mqtt.publish("max/speak", payload)
            except Exception as e:
                print(f"[api] mqtt relay error: {e}")

    def _identity(self, request: web.Request) -> Identity:
        """Extract identity from API request headers."""
        token = None
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
        if not token:
            token = request.headers.get("X-Api-Token", "").strip()

        if token and token in self._tokens:
            info = self._tokens[token]
            return Identity(
                name=info.get("name", "api"),
                role=info.get("role", "guest"),
                source="api_token",
                pid=request.remote or "",
            )

        return Identity(
            name=None, role="anonymous",
            source="unknown", pid=request.remote or "",
        )

    def _require(self, action: str, request: web.Request) -> None:
        """Gate check — raises HTTPForbidden if denied."""
        if not self._gate:
            return
        ident = self._identity(request)
        result = self._gate.check(action, ident)
        if not result.allowed:
            raise web.HTTPForbidden(reason=result.reason)

    def setup(self, app: web.Application) -> None:
        app.router.add_get ("/api/health",   self._health)
        app.router.add_post("/api/chat",     self._chat)
        app.router.add_post("/api/speak",    self._speak)
        app.router.add_post("/api/enroll",   self._enroll)
        app.router.add_post("/api/voice",    self._voice)
        app.router.add_get ("/api/profiles", self._profiles)
        print("[api] workshop endpoints registered on /api/*")

    # ── GET /api/health ──────────────────────────────────────────────────────

    async def _health(self, request: web.Request) -> web.Response:
        self._require("api.health", request)
        return web.json_response({
            "status":   "ok",
            "state":    self._state.get("state", "UNKNOWN"),
            "profiles": len(self._spk._profiles),
            "ts":       int(time.time()),
        })

    # ── POST /api/chat ───────────────────────────────────────────────────────
    # Body: {"message": "hola max", "lang": "en"}
    # Response: {"reply": "...", "speaker": null}

    async def _chat(self, request: web.Request) -> web.Response:
        self._require("api.chat", request)
        try:
            body = await request.json()
        except Exception:
            raise web.HTTPBadRequest(reason="JSON body required")

        text = str(body.get("message", "")).strip()
        lang = str(body.get("lang", "en"))

        if not text:
            raise web.HTTPBadRequest(reason="message required")

        loop  = asyncio.get_running_loop()
        reply = await loop.run_in_executor(
            None, lambda: "".join(self._llm.chat_stream(text))
        )

        # Speak locally + relay to Pi via MQTT
        loop.run_in_executor(None, self._tts.speak, reply, lang)
        self._relay_speak(reply, lang)

        return web.json_response({"reply": reply, "speaker": None})

    # ── POST /api/speak ──────────────────────────────────────────────────────
    # Body: {"text": "Hello everyone!", "lang": "en"}
    # Response: 200 OK — Max speaks through Pi speaker

    async def _speak(self, request: web.Request) -> web.Response:
        self._require("api.speak", request)
        try:
            body = await request.json()
        except Exception:
            raise web.HTTPBadRequest(reason="JSON body required")

        text = str(body.get("text", "")).strip()
        lang = str(body.get("lang", "en"))

        if not text:
            raise web.HTTPBadRequest(reason="text required")

        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, self._tts.speak, text, lang)
        self._relay_speak(text, lang)

        return web.json_response({"status": "speaking", "text": text})

    # ── POST /api/enroll ─────────────────────────────────────────────────────
    # Body: multipart/form-data  →  name=andy  +  audio=<WAV file>
    # Response: {"profile_id": "andy", "name": "andy", "samples": 3, "status": "enrolled"}

    async def _enroll(self, request: web.Request) -> web.Response:
        self._require("api.enroll", request)
        reader = await request.multipart()

        name      = None
        audio_tmp = None

        async for part in reader:
            if part.name == "name":
                name = (await part.read()).decode().strip()
            elif part.name == "audio":
                suffix = _ext_from_part(part)
                with tempfile.NamedTemporaryFile(
                    suffix=suffix, delete=False
                ) as f:
                    audio_tmp = f.name
                    while True:
                        chunk = await part.read_chunk(8192)
                        if not chunk:
                            break
                        f.write(chunk)

        if not name:
            _cleanup(audio_tmp)
            raise web.HTTPBadRequest(reason="name field required")
        if not audio_tmp:
            raise web.HTTPBadRequest(reason="audio file required")

        try:
            loop = asyncio.get_running_loop()
            ok   = await loop.run_in_executor(
                None, self._spk.enroll, name, audio_tmp
            )
        finally:
            _cleanup(audio_tmp)

        if not ok:
            raise web.HTTPInternalServerError(
                reason="Could not extract features — check audio quality")

        count = self._spk._counts.get(name, 0)
        return web.json_response({
            "profile_id": name,
            "name":       name,
            "samples":    count,
            "status":     "enrolled",
            "tip": "Enroll at least 5 samples for reliable recognition" if count < 5 else "Good to go!",
        })

    # ── POST /api/voice ──────────────────────────────────────────────────────
    # Body: multipart/form-data  →  audio=<WAV file>
    # Response: {"transcription": "...", "reply": "...", "speaker": "andy",
    #            "confidence": 0.87, "recognized": true}
    #
    # THIS IS THE WORKSHOP CHALLENGE ENDPOINT.
    # Send your voice → Max transcribes, identifies you, replies by name.

    async def _voice(self, request: web.Request) -> web.Response:
        self._require("api.voice", request)
        reader    = await request.multipart()
        audio_tmp = None

        async for part in reader:
            if part.name == "audio":
                suffix = _ext_from_part(part)
                with tempfile.NamedTemporaryFile(
                    suffix=suffix, delete=False
                ) as f:
                    audio_tmp = f.name
                    while True:
                        chunk = await part.read_chunk(8192)
                        if not chunk:
                            break
                        f.write(chunk)

        if not audio_tmp:
            raise web.HTTPBadRequest(reason="audio file required")

        try:
            loop = asyncio.get_running_loop()

            # Run whisper + speaker ID in parallel
            f_stt = loop.run_in_executor(
                None, self._transcriber.transcribe, audio_tmp)
            f_spk = loop.run_in_executor(
                None, self._spk.identify_all, audio_tmp)

            stt_result, matches = await asyncio.gather(f_stt, f_spk)
            text, lang = stt_result
            text = (text or "").strip()

        finally:
            _cleanup(audio_tmp)

        # Speaker result
        speaker    = None
        confidence = 0.0
        recognized = False
        if matches:
            speaker, confidence = matches[0]
            recognized = speaker is not None

        # Build prompt for LLM
        if recognized:
            preamble = _RECOGNIZED_PROMPT.format(name=speaker)
        else:
            preamble = _UNRECOGNIZED_PROMPT

        prompt = f"{preamble}\n\nThey said: {text!r}" if text else preamble

        reply = await loop.run_in_executor(
            None, lambda: "".join(self._llm.chat_stream(prompt))
        )

        # Speak the reply through Pi speaker (async, don't wait)
        loop.run_in_executor(None, self._tts.speak, reply, lang)
        self._relay_speak(reply, lang)

        return web.json_response({
            "transcription": text,
            "reply":         reply,
            "speaker":       speaker,
            "confidence":    round(confidence, 3),
            "recognized":    recognized,
        })

    # ── GET /api/profiles ────────────────────────────────────────────────────

    async def _profiles(self, request: web.Request) -> web.Response:
        self._require("api.profiles", request)
        return web.json_response(self._spk.profiles())


# ── Helpers ──────────────────────────────────────────────────────────────────

def _ext_from_part(part) -> str:
    """Guess file extension from Content-Disposition filename."""
    filename = part.filename or ""
    if "." in filename:
        return "." + filename.rsplit(".", 1)[-1].lower()
    return ".wav"

def _cleanup(path: str | None) -> None:
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass
