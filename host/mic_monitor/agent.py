# agent.py — LLM agent abstraction
#
# One interface: Agent.chat(message) -> str
# Swap backends by changing get_agent() or passing a different Agent subclass.
#
# Current backends:
#   OllamaAgent  — local Ollama (llama3.2 or any pulled model)
#   NullAgent    — fallback when nothing is available

from __future__ import annotations
import json
import urllib.request
import urllib.error
from abc import ABC, abstractmethod

OLLAMA_HOST  = "http://localhost:11434"
DEFAULT_MODEL = "llama3.2"

SYSTEM_PROMPT = (
    "You are mX, an embedded systems assistant running inside a drone controller. "
    "You are concise, technical, and friendly. "
    "Always reply in the same language the user speaks to you in. "
    "Keep responses under 3 sentences unless asked for more detail."
)


class Agent(ABC):
    @abstractmethod
    def chat(self, message: str) -> str:
        """Send a message, get a response. Maintains conversation history."""
        ...

    @abstractmethod
    def reset(self):
        """Clear conversation history and start fresh."""
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """True if this backend is reachable right now."""
        ...


class OllamaAgent(Agent):
    """
    Talks to a local Ollama instance via its REST API.
    Maintains a rolling conversation so follow-up questions work.

    Requires:
        ollama serve          (start the server)
        ollama pull llama3.2  (or any other model)
    """

    def __init__(self, model: str = DEFAULT_MODEL, host: str = OLLAMA_HOST):
        self.model   = model
        self.host    = host
        self._history: list[dict] = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]

    def set_context(self, context: str):
        """Inject knowledge base context into the system prompt."""
        self._history[0] = {
            "role": "system",
            "content": SYSTEM_PROMPT + "\n\n" + context
        }

    def chat(self, message: str) -> str:
        self._history.append({"role": "user", "content": message})
        payload = json.dumps({
            "model":    self.model,
            "messages": self._history,
            "stream":   False,
        }).encode()
        req = urllib.request.Request(
            f"{self.host}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data  = json.loads(resp.read())
            reply = data["message"]["content"].strip()
            self._history.append({"role": "assistant", "content": reply})
            return reply
        except Exception as e:
            return f"(agent error: {e})"

    def reset(self):
        self._history = [{"role": "system", "content": SYSTEM_PROMPT}]

    def is_available(self) -> bool:
        try:
            urllib.request.urlopen(f"{self.host}/api/tags", timeout=2)
            return True
        except Exception:
            return False


class NullAgent(Agent):
    """Fallback — tells you how to get a real agent running."""

    def chat(self, message: str) -> str:
        return (
            "No agent available. "
            "Run: ollama serve  (in another terminal), "
            "then: ollama pull llama3.2"
        )

    def reset(self):
        pass

    def is_available(self) -> bool:
        return True


def get_agent() -> Agent:
    """Returns the best available agent."""
    candidate = OllamaAgent()
    if candidate.is_available():
        return candidate
    return NullAgent()
