# interfaces/llm.py
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Iterator


class ILLM(ABC):
    @abstractmethod
    def chat_stream(self, message: str) -> Iterator[str]:
        """Stream response tokens. Maintains conversation history."""
        ...

    @abstractmethod
    def set_context(self, context: str) -> None:
        """Inject knowledge-base context into system prompt."""
        ...

    @abstractmethod
    def reset(self) -> None:
        """Clear conversation history."""
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """True if backend is reachable."""
        ...

    def chat(self, message: str) -> str:
        """Non-streaming convenience wrapper."""
        return "".join(self.chat_stream(message))
