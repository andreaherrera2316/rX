# impl/tts/mac_tts.py — macOS `say` TTS
from __future__ import annotations
import shutil, subprocess, threading
from interfaces.tts import ITTS

VOICES = {
    "en": "Daniel", "es": "Reed (Spanish (Spain))",
    "fr": "Reed (French (France))", "de": "Reed (German (Germany))",
    "it": "Reed (Italian (Italy))", "pt": "Luciana",
}
DEFAULT_VOICE = "Daniel"
RATE = 170


class MacTTS(ITTS):
    """macOS built-in `say` command. Zero dependencies."""

    def __init__(self):
        self._speaking    = False
        self._interrupted = False
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def speak(self, text: str, lang: str = "en") -> None:
        voice = VOICES.get(lang, DEFAULT_VOICE)
        self._interrupted = False
        self._speaking    = True
        try:
            proc = subprocess.Popen(
                ["say", "-v", voice, "-r", str(RATE), text],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._lock:
                self._proc = proc
            proc.wait()
        except Exception as e:
            print(f"[tts/mac] error: {e}")
        finally:
            self._speaking = False
            with self._lock:
                if self._proc is proc:
                    self._proc = None

    def interrupt(self) -> None:
        self._interrupted = True
        with self._lock:
            proc = self._proc
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted

    def is_speaking(self) -> bool:
        return self._speaking

    def is_available(self) -> bool:
        return shutil.which("say") is not None
