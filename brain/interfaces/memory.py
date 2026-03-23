# interfaces/memory.py
from __future__ import annotations
from abc import ABC, abstractmethod


class IMemory(ABC):
    @abstractmethod
    def log_message(self, role: str, text: str, lang: str = "en",
                    speaker_name: str | None = None) -> None: ...

    @abstractmethod
    def get_history(self, limit: int = 20) -> list[dict]: ...

    @abstractmethod
    def enroll_speaker(self, name: str) -> int: ...

    @abstractmethod
    def list_speakers(self) -> list[str]: ...

    @abstractmethod
    def forget_speaker(self, name: str) -> bool: ...

    @abstractmethod
    def set_role(self, name: str, role: str) -> None: ...

    @abstractmethod
    def get_role(self, name: str) -> str: ...

    @abstractmethod
    def set_preferred_lang(self, name: str, lang: str) -> None: ...

    @abstractmethod
    def get_speaker_info(self, name: str) -> dict | None: ...

    @abstractmethod
    def set_fact(self, key: str, value: str) -> None: ...

    @abstractmethod
    def get_facts(self) -> dict[str, str]: ...

    @abstractmethod
    def set_preference(self, speaker_name: str, key: str, value: str) -> None: ...

    @abstractmethod
    def get_preferences(self, speaker_name: str) -> dict[str, str]: ...

    @abstractmethod
    def context_for(self, speaker_name: str | None = None) -> str: ...
