# interfaces/tts.py
from __future__ import annotations
from abc import ABC, abstractmethod


class ITTS(ABC):
    @abstractmethod
    def speak(self, text: str, lang: str = "en") -> None:
        """Speak text aloud. Blocks until done or interrupted."""
        ...

    @abstractmethod
    def interrupt(self) -> None:
        """Kill current speech immediately."""
        ...

    @abstractmethod
    def is_speaking(self) -> bool:
        """True while audio is actively playing."""
        ...

    @property
    def was_interrupted(self) -> bool:
        """True if the last speak() was cut short."""
        return False

    @abstractmethod
    def is_available(self) -> bool:
        """True if this backend can produce audio on this machine."""
        ...
