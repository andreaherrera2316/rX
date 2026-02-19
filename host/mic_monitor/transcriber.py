# transcriber.py — Speech-to-text abstraction layer
#
# Adding a new STT backend = add one class that implements Transcriber.
# The rest of the codebase never changes.
#
# Current implementations:
#   WhisperTranscriber  — faster-whisper, large-v3-turbo (best local model 2026)
#   NullTranscriber     — fallback: tells you how to install a real one

from __future__ import annotations
import os, sys
from abc import ABC, abstractmethod

# Suppress HuggingFace Hub "unauthenticated" warning
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


class Transcriber(ABC):
    """
    Interface for any speech-to-text backend.
    Takes a WAV file path, returns a string.
    """

    @abstractmethod
    def transcribe(self, wav_path: str) -> str:
        """Transcribe a WAV file. Returns the recognized text."""
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """True if this backend's dependencies are installed."""
        ...

    @property
    def name(self) -> str:
        return self.__class__.__name__

    def __repr__(self) -> str:
        return f"{self.name}(available={self.is_available()})"


class WhisperTranscriber(Transcriber):
    """
    OpenAI Whisper running locally via faster-whisper.

    Why faster-whisper over openai-whisper:
      - 4x faster on CPU, uses ~2x less RAM
      - Same Whisper model weights, CTranslate2 backend
      - Supports Apple Metal (M-series chips) automatically

    Model sizes (downloaded once, cached in ~/.cache/huggingface/):
      tiny      (~75MB)   — fast, lower accuracy
      base      (~145MB)  — good for clean audio
      small     (~465MB)  — better accuracy
      medium    (~1.5GB)  — very accurate
      large-v3  (~3GB)    — best accuracy
      large-v3-turbo (~800MB) — large-v3 accuracy at ~8x speed ← default

    Install: pip install faster-whisper
    """

    def __init__(
        self,
        model: str = "large-v3-turbo",
        device: str = "auto",
        compute_type: str = "int8",
    ):
        self.model_name   = model
        self.device       = device
        self.compute_type = compute_type
        self._model       = None  # lazy — only loaded on first transcribe()
        self.last_language = "en"  # updated after each transcription

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            with open(os.devnull, "w") as null:
                old_out, old_err = sys.stdout, sys.stderr
                sys.stdout = sys.stderr = null
                try:
                    self._model = WhisperModel(
                        self.model_name,
                        device=self.device,
                        compute_type=self.compute_type,
                    )
                finally:
                    sys.stdout, sys.stderr = old_out, old_err

    def transcribe(self, wav_path: str) -> str:
        self._load()
        with open(os.devnull, "w") as null:
            old_out, old_err = sys.stdout, sys.stderr
            sys.stdout = sys.stderr = null
            try:
                segments, info = self._model.transcribe(wav_path, beam_size=5)
                text = " ".join(seg.text.strip() for seg in segments)
                self.last_language = info.language   # e.g. "en", "es", "fr"
            finally:
                sys.stdout, sys.stderr = old_out, old_err
        return text.strip()

    def is_available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False


class NullTranscriber(Transcriber):
    """
    No-op fallback. Always available. Tells you how to install a real backend.
    """

    def transcribe(self, wav_path: str) -> str:
        return (
            f"No STT backend installed. Your recording is at: {wav_path}\n"
            f"To enable transcription:\n"
            f"  pip install faster-whisper\n"
        )

    def is_available(self) -> bool:
        return True  # always the final fallback


def get_transcriber() -> Transcriber:
    """
    Returns the best available transcriber on this machine.
    Priority order: best model → smaller fallback → null.

    To add a new backend, insert it before NullTranscriber.
    """
    candidates: list[Transcriber] = [
        WhisperTranscriber("large-v3-turbo"),
        WhisperTranscriber("base"),   # smaller fallback if large isn't cached yet
        NullTranscriber(),
    ]
    for t in candidates:
        if t.is_available():
            return t
    return NullTranscriber()
