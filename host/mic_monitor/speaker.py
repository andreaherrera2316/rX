# speaker.py — TTS (text-to-speech) abstraction
#
# One interface: Speaker.speak(text, lang)  — blocking, interruptible
# Speaker.interrupt()                       — kill current speech immediately
# Speaker.agent_samples                     — deque for UI waveform
#
# Current backends:
#   MacSpeaker   — macOS built-in `say` command (zero dependencies)
#   NullSpeaker  — fallback, prints to console only

from __future__ import annotations
import math
import shutil
import subprocess
import threading
import time
import collections
from abc import ABC, abstractmethod

SILENCE   = 2048
WAVE_RATE = 8_000   # synthetic samples per second (matches Pico ADC rate)


class Speaker(ABC):
    agent_samples: collections.deque

    @abstractmethod
    def speak(self, text: str, lang: str = "en"):
        """Speak text aloud. Blocking — returns when done or interrupted."""
        ...

    @abstractmethod
    def interrupt(self):
        """Kill speech immediately."""
        ...

    @abstractmethod
    def is_speaking(self) -> bool:
        """True while audio is actively playing."""
        ...

    @property
    def was_interrupted(self) -> bool:
        """True if the last speak() call was cut short by interrupt()."""
        return False

    @abstractmethod
    def is_available(self) -> bool:
        """True if this backend can produce audio on this machine."""
        ...


class MacSpeaker(Speaker):
    """
    Uses macOS's built-in `say` command.
    Uses Popen instead of run() so interrupt() can kill it from any thread.

    While speaking, fills self.agent_samples with a synthetic speech-like
    waveform so the UI has something to draw in the agent panel.
    """

    RATE  = 170   # words per minute

    VOICES: dict[str, str] = {
        "en": "Daniel",
        "es": "Reed (Spanish (Spain))",
        "fr": "Reed (French (France))",
        "it": "Reed (Italian (Italy))",
        "pt": "Luciana",
        "de": "Reed (German (Germany))",
        "el": "Melina",
    }
    DEFAULT_VOICE = "Daniel"

    def __init__(self):
        self.agent_samples: collections.deque = collections.deque(maxlen=WAVE_RATE * 4)
        self._speaking     = False
        self._interrupted  = False
        self._proc: subprocess.Popen | None = None
        self._proc_lock    = threading.Lock()
        self._gen_thread: threading.Thread | None = None

    def speak(self, text: str, lang: str = "en"):
        """Speak text. Blocks until finished or interrupt() is called."""
        voice = self.VOICES.get(lang, self.DEFAULT_VOICE)
        self._interrupted = False
        self._speaking    = True

        with self._proc_lock:
            self._proc = subprocess.Popen(
                ["say", "-v", voice, "-r", str(self.RATE), text],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        proc = self._proc

        self._gen_thread = threading.Thread(target=self._generate_wave, daemon=True)
        self._gen_thread.start()

        proc.wait()   # blocks here; interrupt() kills proc to unblock

        self._speaking = False
        with self._proc_lock:
            if self._proc is proc:
                self._proc = None

        if self._gen_thread:
            self._gen_thread.join(timeout=0.2)

        # Fade to silence
        for _ in range(80):
            self.agent_samples.append(SILENCE)

    def interrupt(self):
        """Kill current speech immediately."""
        self._interrupted = True
        with self._proc_lock:
            proc = self._proc
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted

    def _generate_wave(self):
        t  = 0.0
        dt = 1.0 / WAVE_RATE
        while self._speaking:
            envelope = 0.55 + 0.45 * math.sin(2 * math.pi * 3.5 * t)
            harmonic = (
                math.sin(2 * math.pi * 180 * t) * 0.50 +
                math.sin(2 * math.pi * 360 * t) * 0.25 +
                math.sin(2 * math.pi * 540 * t) * 0.15 +
                math.sin(2 * math.pi * 720 * t) * 0.10
            )
            sample = int(SILENCE + 700 * envelope * harmonic)
            self.agent_samples.append(max(0, min(4095, sample)))
            t  += dt
            time.sleep(dt * 8)

    def is_speaking(self) -> bool:
        return self._speaking

    def is_available(self) -> bool:
        return shutil.which("say") is not None


class NullSpeaker(Speaker):
    """Fallback — no audio."""

    def __init__(self):
        self.agent_samples: collections.deque = collections.deque(maxlen=100)
        self._interrupted = False

    def speak(self, text: str, lang: str = "en"):
        pass

    def interrupt(self):
        self._interrupted = True

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted

    def is_speaking(self) -> bool:
        return False

    def is_available(self) -> bool:
        return True


def get_speaker() -> Speaker:
    s = MacSpeaker()
    if s.is_available():
        return s
    return NullSpeaker()
