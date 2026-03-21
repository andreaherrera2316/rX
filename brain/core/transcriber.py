# core/transcriber.py — Whisper STT via whisper.cpp subprocess
#
# whisper.cpp runs natively on Pi 4 (aarch64, NEON-optimized).
# No PyTorch required. Binary at /opt/max/whisper.cpp/build/bin/whisper-cli.
# Model at /opt/max/whisper.cpp/models/ggml-small.bin
from __future__ import annotations
import json, os, subprocess, tempfile, wave
from interfaces.transcriber import ITranscriber


WHISPER_BIN   = "/opt/max/whisper.cpp/build/bin/whisper-cli"
WHISPER_MODEL = "/opt/max/whisper.cpp/models/ggml-{model}.bin"


class WhisperTranscriber(ITranscriber):
    """whisper.cpp subprocess transcriber. No torch. Works on Pi 4 aarch64."""

    def __init__(self, model: str = "small"):
        self.model_name     = model
        self._last_language = "en"

    @property
    def last_language(self) -> str:
        return self._last_language

    def transcribe(self, wav_path: str) -> str:
        model_path = WHISPER_MODEL.format(model=self.model_name)
        try:
            result = subprocess.run(
                [
                    WHISPER_BIN,
                    "--model",    model_path,
                    "--file",     wav_path,
                    "--output-json",
                    "--no-prints",
                    "--language", "auto",
                ],
                capture_output=True, text=True, timeout=60,
            )
            # whisper-cli writes <wav_path>.json
            json_path = wav_path + ".json"
            if os.path.exists(json_path):
                with open(json_path) as f:
                    data = json.load(f)
                os.unlink(json_path)
                segments = data.get("transcription", [])
                text = " ".join(s.get("text", "").strip() for s in segments)
                # language is in result.stderr or first segment
                lang = data.get("result", {}).get("language", "en")
                self._last_language = lang or "en"
                return text.strip()
            # fallback: parse stdout
            lines = [l.strip() for l in result.stdout.splitlines() if l.strip()]
            return " ".join(lines).strip()
        except subprocess.TimeoutExpired:
            print("[transcriber] whisper timed out")
            return ""
        except Exception as e:
            print(f"[transcriber] error: {e}")
            return ""

    def is_available(self) -> bool:
        return (
            os.path.exists(WHISPER_BIN) and
            os.path.exists(WHISPER_MODEL.format(model=self.model_name))
        )


class NullTranscriber(ITranscriber):
    def transcribe(self, wav_path: str) -> str:
        return ""

    @property
    def last_language(self) -> str:
        return "en"

    def is_available(self) -> bool:
        return True


def get_transcriber(model: str = "small") -> ITranscriber:
    t = WhisperTranscriber(model)
    if t.is_available():
        print(f"[transcriber] using whisper.cpp/{model}")
        return t
    print("[transcriber] whisper.cpp not found — using NullTranscriber")
    return NullTranscriber()
