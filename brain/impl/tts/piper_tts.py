# impl/tts/piper_tts.py — Piper + espeak + NullTTS cascade (Pi 4)
from __future__ import annotations
import os, shutil, subprocess, threading
from interfaces.tts import ITTS


class PiperTTS(ITTS):
    """Piper neural TTS via subprocess → aplay. Pi 4 primary."""

    VOICES = {
        "en": "en_GB-cori-high.onnx",
        "es": "es_ES-sharvard-medium.onnx",
        "fr": "fr_FR-siwis-medium.onnx",
        "it": "it_IT-paola-medium.onnx",
        "de": "de_DE-kerstin-low.onnx",
        # "pt" intentionally absent — no female Piper voice exists yet.
        # Falls back to DEFAULT (British English) until one is available.
    }
    DEFAULT = "en_GB-cori-high.onnx"

    def __init__(self, models_dir: str = "/opt/max/tts"):
        self._models_dir  = models_dir
        self._speaking    = False
        self._interrupted = False
        self._piper: subprocess.Popen | None = None
        self._aplay: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def speak(self, text: str, lang: str = "en") -> None:
        model = f"{self._models_dir}/{self.VOICES.get(lang, self.DEFAULT)}"
        self._interrupted = False
        self._speaking    = True
        tmp = None
        try:
            import tempfile
            fd, tmp = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            piper = subprocess.Popen(
                [self._piper_bin(), "--model", model, "--output_file", tmp],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
            with self._lock:
                self._piper = piper
            piper.stdin.write(text.encode())
            piper.stdin.close()
            piper.wait()
            if self._interrupted:
                return
            play = subprocess.Popen(
                ["pw-play", tmp],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._lock:
                self._aplay = play
            play.wait()
        except Exception as e:
            print(f"[tts/piper] error: {e}")
        finally:
            self._speaking = False
            with self._lock:
                self._piper = self._aplay = None
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def interrupt(self) -> None:
        self._interrupted = True
        with self._lock:
            procs = [self._aplay, self._piper]
        for p in procs:
            if p and p.poll() is None:
                try:
                    p.kill(); p.wait()
                except Exception:
                    pass

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted

    def is_speaking(self) -> bool:
        return self._speaking

    PIPER_BIN = "/opt/max/tts/piper/piper"

    def is_available(self) -> bool:
        return (os.path.exists(self.PIPER_BIN) or
                shutil.which("piper") is not None)

    def _piper_bin(self) -> str:
        return self.PIPER_BIN if os.path.exists(self.PIPER_BIN) else "piper"


class EspeakTTS(ITTS):
    """espeak fallback — always on Pi OS."""

    def __init__(self):
        self._speaking    = False
        self._interrupted = False
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def speak(self, text: str, lang: str = "en") -> None:
        self._interrupted = False
        self._speaking    = True
        try:
            proc = subprocess.Popen(
                ["espeak", "-v", lang[:2], "-s", "150", text],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._lock:
                self._proc = proc
            proc.wait()
        except Exception as e:
            print(f"[tts/espeak] error: {e}")
        finally:
            self._speaking = False

    def interrupt(self) -> None:
        self._interrupted = True
        with self._lock:
            proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.kill(); proc.wait()
            except Exception:
                pass

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted

    def is_speaking(self) -> bool:
        return self._speaking

    def is_available(self) -> bool:
        return shutil.which("espeak") is not None


class NullTTS(ITTS):
    """Prints text. Always available. Used in tests."""

    def __init__(self):
        self._interrupted = False

    def speak(self, text: str, lang: str = "en") -> None:
        print(f"[tts/null] {text!r}")

    def interrupt(self) -> None:
        self._interrupted = True

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted

    def is_speaking(self) -> bool:
        return False

    def is_available(self) -> bool:
        return True


def get_pi_tts(models_dir: str = "/opt/max/tts") -> ITTS:
    for tts in [PiperTTS(models_dir), EspeakTTS(), NullTTS()]:
        if tts.is_available():
            print(f"[tts] using {tts.__class__.__name__}")
            return tts
    return NullTTS()
