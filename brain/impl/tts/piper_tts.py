# impl/tts/piper_tts.py — Piper + espeak + NullTTS cascade (Pi 4)
from __future__ import annotations
import os, shutil, subprocess, threading
from interfaces.tts import ITTS


def detect_lang(text: str) -> str | None:
    """Auto-detect language from text. Returns 2-letter code or None."""
    try:
        from langdetect import detect
        code = detect(text)
        # Normalize: "zh-cn" → "zh", "zh-tw" → "zh", etc.
        code = code.replace("-", "_").split("_")[0]
        # Map closely related languages to ones we have voices for
        ALIASES = {
            "mk": "ru",  # Macedonian → Russian (Cyrillic script confusion)
            "da": "sv",   # Danish → Swedish (close Scandinavian)
            "no": "sv",   # Norwegian → Swedish
            "nb": "sv",   # Norwegian Bokmål → Swedish
            "nn": "sv",   # Norwegian Nynorsk → Swedish
            "gl": "pt",   # Galician → Portuguese (→ Spanish fallback)
            "af": "nl",   # Afrikaans → Dutch
            "be": "ru",   # Belarusian → Russian
            "bg": "ru",   # Bulgarian → Russian
            "sr": "ru",   # Serbian → Russian
            "hr": "de",   # Croatian → German (Central European fallback)
            "sk": "pl",   # Slovak → Polish
            "cs": "de",   # Czech → German
        }
        return ALIASES.get(code, code)
    except Exception:
        return None


class PiperTTS(ITTS):
    """Piper neural TTS via subprocess → pw-play. Pi 4 primary."""

    # Full female voice catalogue — all Piper models, best quality per language
    VOICES = {
        # English
        "en":    "en_GB-cori-high.onnx",           # British female (default)
        "en_gb": "en_GB-cori-high.onnx",           # British female
        "en_us": "en_US-lessac-high.onnx",         # US female, pro narrator
        # Spanish
        "es":    "es_ES-sharvard-medium.onnx",     # Spain female
        "es_ar": "es_AR-daniela-high.onnx",        # Argentine female
        # French
        "fr":    "fr_FR-siwis-medium.onnx",        # French female
        # Italian
        "it":    "it_IT-paola-medium.onnx",        # Italian female
        # German
        "de":    "de_DE-kerstin-low.onnx",         # German female
        # Portuguese — no female Piper voice exists; Spanish is phonetically closest
        "pt":    "es_AR-daniela-high.onnx",        # → Argentine Spanish fallback
        # Chinese
        "zh":    "zh_CN-huayan-medium.onnx",       # Mandarin female
        "zh_cn": "zh_CN-huayan-medium.onnx",
        # Russian
        "ru":    "ru_RU-irina-medium.onnx",        # Russian female
        # Ukrainian
        "uk":    "uk_UA-lada-x_low.onnx",          # Ukrainian female
        # Polish
        "pl":    "pl_PL-gosia-medium.onnx",        # Polish female
        # Greek
        "el":    "el_GR-rapunzelina-medium.onnx",  # Greek female
        # Dutch
        "nl":    "nl_BE-nathalie-medium.onnx",     # Dutch female
        # Swedish
        "sv":    "sv_SE-lisa-medium.onnx",          # Swedish female
        # Hungarian
        "hu":    "hu_HU-anna-medium.onnx",          # Hungarian female
        # Catalan
        "ca":    "ca_ES-upc_ona-medium.onnx",      # Catalan female
        # Hindi
        "hi":    "hi_IN-priyamvada-medium.onnx",   # Hindi female
    }
    DEFAULT = "en_GB-cori-high.onnx"

    def __init__(self, models_dir: str = "/opt/max/tts"):
        self._models_dir  = models_dir
        self._speaking    = False
        self._interrupted = False
        self._piper: subprocess.Popen | None = None
        self._aplay: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def resolve_voice(self, text: str, lang: str = "en") -> str:
        """Pick the right voice model: auto-detect from text, fall back to lang hint."""
        detected = detect_lang(text) if len(text) >= 12 else None
        chosen = detected or lang
        model_file = self.VOICES.get(chosen, self.DEFAULT)
        # Check if model file actually exists, fall back to DEFAULT if not
        model_path = f"{self._models_dir}/{model_file}"
        if not os.path.exists(model_path):
            model_file = self.DEFAULT
            model_path = f"{self._models_dir}/{model_file}"
        return model_path

    def speak(self, text: str, lang: str = "en") -> None:
        model = self.resolve_voice(text, lang)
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
