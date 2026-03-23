# tests/conftest.py — shared mock implementations
#
# All mocks implement the real interfaces — same contract as production code.
# Tests inject these instead of real hardware/network dependencies.

from __future__ import annotations

import asyncio
import struct
import wave
from pathlib import Path
from typing import Callable, Iterator

import pytest

from interfaces.audio_source import IAudioSource
from interfaces.event_bus    import IEventBus
from interfaces.gate         import IGate, Identity, GateResult
from interfaces.llm          import ILLM
from interfaces.tts          import ITTS
from interfaces.memory       import IMemory
from interfaces.transcriber  import ITranscriber
from interfaces.speaker_id   import ISpeakerID


# ── Mock implementations ──────────────────────────────────────────────────────

class MockEventBus(IEventBus):
    def __init__(self):
        self.events: list = []

    def emit(self, event) -> None:
        self.events.append(event)

    def of_type(self, *event_types) -> list:
        return [e for e in self.events if isinstance(e, event_types)]

    def last(self, event_type):
        matches = self.of_type(event_type)
        return matches[-1] if matches else None


class MockLLM(ILLM):
    def __init__(self, response: str = "Hello there."):
        self._response = response
        self.calls:    list[str] = []
        self.context:  str = ""

    def chat_stream(self, message: str) -> Iterator[str]:
        self.calls.append(message)
        yield self._response

    def set_context(self, context: str) -> None:
        self.context = context

    def reset(self) -> None:
        self.calls.clear()

    def is_available(self) -> bool:
        return True


class MockTTS(ITTS):
    def __init__(self):
        self.spoken:      list[tuple[str, str]] = []
        self._interrupted = False
        self._speaking    = False

    def speak(self, text: str, lang: str = "en") -> None:
        self._speaking    = True
        self._interrupted = False
        self.spoken.append((text, lang))
        self._speaking = False

    def interrupt(self) -> None:
        self._interrupted = True

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted

    def is_speaking(self) -> bool:
        return self._speaking

    def is_available(self) -> bool:
        return True


class MockTranscriber(ITranscriber):
    def __init__(self, text: str = "hello max", lang: str = "en"):
        self._text = text
        self._lang = lang

    def transcribe(self, wav_path: str) -> tuple[str, str]:
        return self._text, self._lang

    def is_available(self) -> bool:
        return True


class MockSpeakerID(ISpeakerID):
    def __init__(self, result: list | None = None):
        self._result = result or []

    def identify_all(self, wav_path: str) -> list[tuple[str | None, float]]:
        return self._result

    def enroll(self, name: str, wav_path: str) -> bool:
        return True

    def is_available(self) -> bool:
        return True


class MockMemory(IMemory):
    def __init__(self):
        self.messages: list[dict] = []
        self._facts:   dict[str, str] = {}
        self._prefs:   dict[str, dict] = {}
        self._speakers: list[str] = []
        self._roles:   dict[str, str] = {}
        self._langs:   dict[str, str] = {}

    def log_message(self, role, text, lang="en", speaker_name=None):
        self.messages.append({"role": role, "text": text, "lang": lang})

    def get_history(self, limit=20):
        return self.messages[-limit:]

    def enroll_speaker(self, name):
        if name not in self._speakers:
            self._speakers.append(name)
        return self._speakers.index(name)

    def list_speakers(self):
        return list(self._speakers)

    def forget_speaker(self, name):
        if name in self._speakers:
            self._speakers.remove(name)
            self._prefs.pop(name, None)
            self._roles.pop(name, None)
            self._langs.pop(name, None)
            return True
        return False

    def set_role(self, name, role):
        self.enroll_speaker(name)
        self._roles[name] = role

    def get_role(self, name):
        return self._roles.get(name, "guest")

    def set_preferred_lang(self, name, lang):
        self.enroll_speaker(name)
        self._langs[name] = lang

    def get_speaker_info(self, name):
        if name not in self._speakers:
            return None
        return {
            "name": name,
            "role": self._roles.get(name, "guest"),
            "preferred_lang": self._langs.get(name),
            "preferences": self.get_preferences(name),
        }

    def set_fact(self, key, value):
        self._facts[key] = value

    def get_facts(self):
        return dict(self._facts)

    def set_preference(self, speaker_name, key, value):
        self._prefs.setdefault(speaker_name, {})[key] = value

    def get_preferences(self, speaker_name):
        return dict(self._prefs.get(speaker_name, {}))

    def context_for(self, speaker_name=None):
        return ""


class MockGate(IGate):
    """Test gate — allows everything by default, records all checks."""

    def __init__(self, allow: bool = True):
        self._allow = allow
        self.checks: list[tuple[str, Identity]] = []

    def check(self, action: str, identity: Identity) -> GateResult:
        self.checks.append((action, identity))
        return GateResult(
            allowed=self._allow,
            action=action,
            identity=identity,
            reason="" if self._allow else "mock denied",
        )


class ControllableAudioSource(IAudioSource):
    """
    Test audio source driven externally from test code.
    Call .connect(), .chunk(), .disconnect() to simulate peripheral events.
    Brain.run() blocks inside this source — drive it from a separate task.
    """

    def __init__(self):
        self._on_chunk:      Callable | None = None
        self._on_connect:    Callable | None = None
        self._on_disconnect: Callable | None = None
        self._running = False

    async def start(self, on_chunk, on_connect, on_disconnect) -> None:
        self._on_chunk      = on_chunk
        self._on_connect    = on_connect
        self._on_disconnect = on_disconnect
        self._running       = True
        while self._running:
            await asyncio.sleep(0.01)

    def stop(self) -> None:
        self._running = False

    def connect(self, pid: str = "ear_01", ptype: str = "ear",
                fmt: str = "pcm_8bit_8khz") -> None:
        assert self._on_connect, "source not started"
        self._on_connect(pid, ptype, fmt)

    def disconnect(self, pid: str = "ear_01") -> None:
        assert self._on_disconnect
        self._on_disconnect(pid)

    def chunk(self, pid: str, data: bytes,
              fmt: str = "pcm_8bit_8khz") -> None:
        assert self._on_chunk
        self._on_chunk(pid, data, fmt)


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def events() -> MockEventBus:
    return MockEventBus()

@pytest.fixture
def llm() -> MockLLM:
    return MockLLM()

@pytest.fixture
def tts() -> MockTTS:
    return MockTTS()

@pytest.fixture
def transcriber() -> MockTranscriber:
    return MockTranscriber()

@pytest.fixture
def speaker_id() -> MockSpeakerID:
    return MockSpeakerID()

@pytest.fixture
def memory() -> MockMemory:
    return MockMemory()

@pytest.fixture
def gate() -> MockGate:
    return MockGate()

@pytest.fixture
def source() -> ControllableAudioSource:
    return ControllableAudioSource()


# ── WAV helpers ───────────────────────────────────────────────────────────────

def make_wav(path: Path, samples: list[int],
             sample_rate: int = 8000) -> str:
    """Write 16-bit signed PCM WAV. Returns path string."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        for s in samples:
            wf.writeframes(struct.pack("<h", max(-32768, min(32767, s))))
    return str(path)


def silence_wav(path: Path, duration_s: float = 1.0,
                sample_rate: int = 8000) -> str:
    return make_wav(path, [0] * int(duration_s * sample_rate), sample_rate)


def loud_wav(path: Path, duration_s: float = 1.0,
             sample_rate: int = 8000) -> str:
    """WAV full of loud samples (will pass VAD threshold)."""
    return make_wav(path, [20000] * int(duration_s * sample_rate), sample_rate)
