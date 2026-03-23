# impl/tts/capture_tts.py — TTS wrapper that forks audio to WebSocket clients
#
# Wraps any ITTS (PiperTTS, EspeakTTS) and captures the raw PCM output.
# Audio goes to both the local speaker (aplay) and a callback for remote clients.

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from typing import Callable

from interfaces.tts import ITTS


class CaptureTTS(ITTS):
    """
    Wraps a PiperTTS-like backend to capture raw PCM audio.
    Sends audio to both aplay (local) and on_audio callback (WebSocket).
    """

    def __init__(self, inner: ITTS,
                 on_audio: Callable[[bytes], None] | None = None):
        self._inner = inner
        self._on_audio = on_audio
        self._speaking = False
        self._interrupted = False
        self._piper: subprocess.Popen | None = None
        self._aplay: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def speak(self, text: str, lang: str = "en") -> None:
        # If inner TTS is not PiperTTS or no callback, just delegate
        if self._on_audio is None or not self._is_piper():
            self._inner.speak(text, lang)
            return

        self._interrupted = False
        self._speaking = True

        import tempfile
        tmp = None
        try:
            model = self._get_model_path(text, lang)
            piper_bin = self._get_piper_bin()

            # Generate raw PCM from piper
            piper = subprocess.Popen(
                [piper_bin, "--model", model, "--output_raw"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL)

            with self._lock:
                self._piper = piper

            piper.stdin.write(text.encode())
            piper.stdin.close()

            # Collect raw PCM, send chunks to WebSocket callback
            pcm_chunks = []
            CHUNK = 4096
            while True:
                data = piper.stdout.read(CHUNK)
                if not data:
                    break
                if self._interrupted:
                    break
                pcm_chunks.append(data)
                if self._on_audio:
                    try:
                        self._on_audio(data)
                    except Exception:
                        pass
            piper.wait()

            if self._interrupted or not pcm_chunks:
                return

            # Write WAV file for pw-play (BT speaker needs PipeWire)
            import struct
            pcm_data = b"".join(pcm_chunks)
            fd, tmp = tempfile.mkstemp(suffix=".wav")
            with os.fdopen(fd, "wb") as f:
                # WAV header: 22050 Hz, 16-bit, mono
                f.write(b"RIFF")
                f.write(struct.pack("<I", 36 + len(pcm_data)))
                f.write(b"WAVEfmt ")
                f.write(struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16))
                f.write(b"data")
                f.write(struct.pack("<I", len(pcm_data)))
                f.write(pcm_data)

            play = subprocess.Popen(
                ["pw-play", tmp],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with self._lock:
                self._aplay = play
            play.wait()

        except Exception as e:
            print(f"[tts/capture] error: {e}")
            # Fall back to inner TTS on error
            self._inner.speak(text, lang)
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
                    p.kill()
                    p.wait()
                except Exception:
                    pass
        self._inner.interrupt()

    @property
    def was_interrupted(self) -> bool:
        return self._interrupted or self._inner.was_interrupted

    def is_speaking(self) -> bool:
        return self._speaking or self._inner.is_speaking()

    def is_available(self) -> bool:
        return self._inner.is_available()

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _is_piper(self) -> bool:
        """Check if inner TTS is PiperTTS (has PIPER_BIN attribute)."""
        return hasattr(self._inner, "PIPER_BIN")

    def _get_piper_bin(self) -> str:
        if hasattr(self._inner, "_piper_bin"):
            return self._inner._piper_bin()
        return "piper"

    def _get_model_path(self, text: str, lang: str) -> str:
        """Resolve voice model — delegates to inner TTS auto-detect if available."""
        if hasattr(self._inner, "resolve_voice"):
            return self._inner.resolve_voice(text, lang)
        if hasattr(self._inner, "VOICES") and hasattr(self._inner, "_models_dir"):
            voices = self._inner.VOICES
            default = getattr(self._inner, "DEFAULT", "en_GB-cori-high.onnx")
            model_file = voices.get(lang, default)
            return f"{self._inner._models_dir}/{model_file}"
        return ""
