# interfaces/event_bus.py
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


# ── Events ────────────────────────────────────────────────────────────────────

@dataclass
class PeripheralConnected:
    pid:   str
    ptype: str
    fmt:   str

@dataclass
class PeripheralDisconnected:
    pid: str

@dataclass
class VADOnset:
    pid: str

@dataclass
class Transcription:
    pid:        str
    text:       str
    lang:       str
    speaker:    str | None
    confidence: float

@dataclass
class StateChange:
    """LISTENING | CAPTURING | PROCESSING | SPEAKING"""
    state: str

@dataclass
class AudioLevel:
    """Volume reading from an ear — for waveform display."""
    pid:     str
    vol_pct: float

@dataclass
class ReplyStarted:
    pass

@dataclass
class ReplyToken:
    token: str

@dataclass
class ReplyComplete:
    text: str
    lang: str

@dataclass
class TTSSpeaking:
    text: str

@dataclass
class TTSDone:
    pass

@dataclass
class TTSInterrupted:
    pass


# ── Interface ─────────────────────────────────────────────────────────────────

class IEventBus(ABC):
    """
    Observer bus. Brain emits events; anything can subscribe.

    Implementations:
        NullEventBus      — no-op (headless, silent)
        PrintEventBus     — stdout (systemd journal, dev)
        MQTTEventBus      — publish to MQTT topics (remote observers)
        CursesEventBus    — draw the terminal UI
        CompositeEventBus — fan out to multiple buses simultaneously
    """

    @abstractmethod
    def emit(self, event) -> None:
        """Emit an event to all observers."""
        ...

    def start(self) -> None:
        """Optional: called by Brain before audio starts. Override if needed."""

    def stop(self) -> None:
        """Optional: called by Brain on shutdown. Override for cleanup."""
