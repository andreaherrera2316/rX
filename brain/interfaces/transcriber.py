# interfaces/transcriber.py
from __future__ import annotations
from abc import ABC, abstractmethod


class ITranscriber(ABC):
    @abstractmethod
    def transcribe(self, wav_path: str) -> tuple[str, str]:
        """Transcribe a WAV file. Returns (text, lang_code)."""
        ...

    @abstractmethod
    def is_available(self) -> bool: ...
