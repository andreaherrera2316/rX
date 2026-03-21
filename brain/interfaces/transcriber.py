# interfaces/transcriber.py
from __future__ import annotations
from abc import ABC, abstractmethod


class ITranscriber(ABC):
    @abstractmethod
    def transcribe(self, wav_path: str) -> str:
        """Transcribe a WAV file. Returns recognized text."""
        ...

    @abstractmethod
    def is_available(self) -> bool: ...

    @property
    def last_language(self) -> str:
        return "en"
