# interfaces/speaker_id.py
from __future__ import annotations
from abc import ABC, abstractmethod


class ISpeakerID(ABC):
    @abstractmethod
    def identify_all(self, wav_path: str) -> list[tuple[str | None, float]]:
        """
        Detect all speakers in a clip.
        Returns [(name, confidence)] sorted by confidence desc.
        name is None if no enrolled profile matched.
        """
        ...

    @abstractmethod
    def enroll(self, name: str, wav_path: str) -> bool:
        """Register a person's voice from a WAV sample. Returns True on success."""
        ...

    @abstractmethod
    def is_available(self) -> bool: ...
