# impl/events/ws_bus.py — broadcast brain events to WebSocket clients
#
# Shares the aiohttp server from WebSocketAudioSource.
# Connected browsers receive JSON events on /ws/events.

from __future__ import annotations

import json

from interfaces.event_bus import (IEventBus, PeripheralConnected,
    PeripheralDisconnected, Transcription, StateChange, AudioLevel,
    ReplyStarted, ReplyToken, ReplyComplete,
    TTSSpeaking, TTSDone, TTSInterrupted)


class WebSocketEventBus(IEventBus):
    """Broadcasts brain events as JSON to connected WebSocket clients."""

    def __init__(self, ws_source):
        """ws_source: WebSocketAudioSource instance (has broadcast_event method)."""
        self._ws = ws_source

    def emit(self, event) -> None:
        payload = None

        match event:
            case StateChange(state=s):
                payload = {"type": "state", "state": s}

            case Transcription(pid=pid, text=text, lang=lang,
                               speaker=spk, confidence=conf):
                payload = {
                    "type": "transcription",
                    "pid": pid, "text": text, "lang": lang,
                    "speaker": spk, "confidence": conf,
                }

            case ReplyStarted():
                payload = {"type": "reply_started"}

            case ReplyToken(token=tok):
                payload = {"type": "reply_token", "token": tok}

            case ReplyComplete(text=text, lang=lang):
                payload = {"type": "reply_complete", "text": text, "lang": lang}

            case TTSSpeaking(text=text):
                payload = {"type": "tts_speaking", "text": text}

            case TTSDone():
                payload = {"type": "tts_done"}

            case TTSInterrupted():
                payload = {"type": "tts_interrupted"}

            case AudioLevel(pid=pid, vol_pct=vol):
                payload = {"type": "audio_level", "pid": pid, "vol_pct": round(vol, 1)}

            case PeripheralConnected(pid=pid, ptype=ptype, fmt=fmt):
                payload = {
                    "type": "peripheral_connected",
                    "pid": pid, "ptype": ptype, "fmt": fmt,
                }

            case PeripheralDisconnected(pid=pid):
                payload = {"type": "peripheral_disconnected", "pid": pid}

        if payload is not None:
            try:
                self._ws.broadcast_event(json.dumps(payload))
            except Exception as e:
                print(f"[ws-event] broadcast error: {e}")
