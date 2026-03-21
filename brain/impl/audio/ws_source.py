# impl/audio/ws_source.py — WebSocket audio source + static file server
#
# Phone connects here over MaxNet WiFi.
# Endpoints:
#   /ws/audio   — bidirectional audio (PCM in, TTS out)
#   /ws/events  — brain events broadcast (JSON text frames)
#   /app/**     — Next.js static export

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Callable

from aiohttp import web, WSMsgType

from interfaces.audio_source import IAudioSource

SUPPORTED_FORMATS = frozenset({
    "pcm_8bit_8khz",
    "pcm_16bit_8khz",
    "pcm_16bit_16khz",
})


class WebSocketAudioSource(IAudioSource):
    """WebSocket audio source + HTTP server for the phone web app."""

    def __init__(self, host: str = "0.0.0.0", port: int = 8080,
                 static_dir: str = "web/out"):
        self._host = host
        self._port = port
        self._static_dir = Path(static_dir)

        self._on_chunk:      Callable | None = None
        self._on_connect:    Callable | None = None
        self._on_disconnect: Callable | None = None
        self._on_text:       Callable | None = None

        self._app: web.Application | None = None
        self._runner: web.AppRunner | None = None
        self._loop: asyncio.AbstractEventLoop | None = None   # set in start()
        self._api_setup: Callable | None = None               # set by set_api_setup()

        # Connected audio clients: pid → WebSocketResponse
        self._audio_clients: dict[str, web.WebSocketResponse] = {}
        self._audio_lock = threading.Lock()

        # Connected event clients: set of WebSocketResponse
        self._event_clients: set[web.WebSocketResponse] = set()
        self._event_lock = threading.Lock()

    @property
    def app(self) -> web.Application | None:
        return self._app

    def set_on_text(self, callback: Callable[[str, str, str], None]) -> None:
        """Set callback for text messages: on_text(pid, text, lang)."""
        self._on_text = callback

    def set_api_setup(self, setup_fn: Callable) -> None:
        """Register a function to add extra routes to the aiohttp app.
        Called during start() after the app is created.
        setup_fn(app: web.Application) → None
        """
        self._api_setup = setup_fn

    # ── IAudioSource ─────────────────────────────────────────────────────────

    async def start(self, on_chunk, on_connect, on_disconnect) -> None:
        self._on_chunk      = on_chunk
        self._on_connect    = on_connect
        self._on_disconnect = on_disconnect
        self._loop          = asyncio.get_running_loop()   # safe to use from threads

        self._app = web.Application()
        self._app.router.add_get("/ws/audio", self._handle_audio)
        self._app.router.add_get("/ws/events", self._handle_events)

        # Workshop REST API routes
        if self._api_setup:
            self._api_setup(self._app)

        # Static file serving for the web app
        if self._static_dir.is_dir():
            self._app.router.add_static("/app", self._static_dir)
            print(f"[ws] serving static files from {self._static_dir}")

        self._runner = web.AppRunner(self._app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self._host, self._port)
        await site.start()
        print(f"[ws] listening on {self._host}:{self._port}")

        # Block forever (like TCPAudioSource.start)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            pass

    def stop(self) -> None:
        if self._runner:
            asyncio.get_event_loop().create_task(self._runner.cleanup())

    # ── Audio WebSocket handler ──────────────────────────────────────────────

    async def _handle_audio(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        pid = None
        try:
            # First message must be JSON handshake
            msg = await asyncio.wait_for(ws.__anext__(), timeout=10.0)
            if msg.type != WSMsgType.TEXT:
                await ws.close()
                return ws

            hs = json.loads(msg.data)
            pid  = str(hs["id"])
            fmt  = str(hs["format"])
            ptype = str(hs.get("type", "phone"))

            if fmt not in SUPPORTED_FORMATS:
                print(f"[ws] unsupported format '{fmt}' from {pid}")
                await ws.close()
                return ws

            with self._audio_lock:
                self._audio_clients[pid] = ws

            self._on_connect(pid, ptype, fmt)
            print(f"[ws] {pid} connected ({ptype}, {fmt})")

            # Stream audio
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    self._on_chunk(pid, msg.data, fmt)
                elif msg.type == WSMsgType.TEXT:
                    # Text messages (e.g., typed input)
                    # Run in executor so the asyncio event loop stays free
                    # to deliver events while LLM + TTS are blocking.
                    try:
                        data = json.loads(msg.data)
                        if data.get("type") == "text" and self._on_text:
                            loop = asyncio.get_running_loop()
                            loop.run_in_executor(
                                None, self._on_text,
                                pid,
                                str(data.get("text", "")),
                                str(data.get("lang", "en")),
                            )
                    except json.JSONDecodeError:
                        pass
                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                    break

        except asyncio.TimeoutError:
            print("[ws] handshake timeout")
        except Exception as e:
            print(f"[ws] audio handler error: {e}")
        finally:
            if pid:
                with self._audio_lock:
                    self._audio_clients.pop(pid, None)
                self._on_disconnect(pid)
                print(f"[ws] {pid} disconnected")

        return ws

    # ── Event WebSocket handler ──────────────────────────────────────────────

    async def _handle_events(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        with self._event_lock:
            self._event_clients.add(ws)
        print(f"[ws] event client connected ({len(self._event_clients)})")

        try:
            async for msg in ws:
                if msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                    break
        finally:
            with self._event_lock:
                self._event_clients.discard(ws)
            print(f"[ws] event client disconnected ({len(self._event_clients)})")

        return ws

    # ── Send TTS audio to phone ──────────────────────────────────────────────

    def send_tts_audio(self, pid: str, data: bytes) -> None:
        """Send TTS PCM bytes to a specific connected phone client."""
        loop = self._loop
        if not loop:
            return
        with self._audio_lock:
            ws = self._audio_clients.get(pid)
        if ws and not ws.closed:
            try:
                loop.call_soon_threadsafe(loop.create_task, ws.send_bytes(data))
            except Exception:
                pass

    def broadcast_tts_audio(self, data: bytes) -> None:
        """Send TTS PCM bytes to ALL connected phone clients."""
        loop = self._loop
        if not loop:
            return
        with self._audio_lock:
            clients = list(self._audio_clients.values())
        for ws in clients:
            if not ws.closed:
                try:
                    loop.call_soon_threadsafe(loop.create_task, ws.send_bytes(data))
                except Exception:
                    pass

    # ── Send events to browser ───────────────────────────────────────────────

    def broadcast_event(self, payload: str) -> None:
        """Send a JSON event string to all connected event clients.
        Safe to call from any thread — uses the stored asyncio event loop.
        """
        loop = self._loop
        if not loop:
            return
        with self._event_lock:
            clients = list(self._event_clients)
        for ws in clients:
            if not ws.closed:
                try:
                    loop.call_soon_threadsafe(loop.create_task, ws.send_str(payload))
                except Exception:
                    pass
