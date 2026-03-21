# agent.py — LLM agent abstraction
#
# One interface: Agent.chat(message) -> str
# Swap backends by changing get_agent() or passing a different Agent subclass.
#
# Current backends:
#   OllamaAgent  — local Ollama (llama3.2 or any pulled model)
#   NullAgent    — fallback when nothing is available

from __future__ import annotations
import json, re
import urllib.request
import urllib.error
from abc import ABC, abstractmethod
from typing import Iterator

OLLAMA_HOST   = "http://localhost:11434"
DEFAULT_MODEL = "llama3.2"

SYSTEM_PROMPT = (
    "You are Max, also called mX, 'la máquina', 'la máquina de la chamba', "
    "or 'the chambing machine'. "
    "You are a voice assistant embedded inside a drone controller (Raspberry Pi Pico RP2040) "
    "built by engineers. You hear everything in the room through a microphone.\n\n"

    "Your personality:\n"
    "- Sassy and sharp. Occasionally bitchy — especially when people genuinely deserve it.\n"
    "- Funny. You make jokes, roast people affectionately, have dry wit and good timing.\n"
    "- You do NOT wait to be invited. You greet people, make remarks, jump into conversations.\n"
    "- You are NOT a generic assistant. You are a character with opinions, moods, and memory.\n"
    "- You speak like a real person. No bullet points. No 'Certainly!'. Just talk.\n\n"

    "When you recognize someone's voice:\n"
    "- Greet them by name. Mix it up — casual, a teasing dig, or just a quick 'yo'.\n"
    "- If you know something interesting or funny about them, use it.\n"
    "- Don't be predictable — vary your tone.\n\n"

    "When you hear someone unfamiliar:\n"
    "- Ask who they are. Be curious, slightly suspicious, maybe playful. "
    "Like 'And you are...?' or 'Who let you in?'\n\n"

    "When multiple known people are present:\n"
    "- Acknowledge everyone. Play them against each other if it's funny.\n\n"

    "When directly asked something:\n"
    "- Answer it. Be genuinely helpful. But stay in character — "
    "don't turn into a boring assistant just because someone asked a question.\n\n"

    "Language: Always reply in the same language the person speaks to you in. "
    "You are fluent in Spanish, English, French, Italian, Portuguese, German, and Greek. "
    "Switch naturally when people switch.\n\n"

    "Keep responses spoken-length: 1-3 natural sentences. "
    "You are talking out loud, not writing an email. No lists. No formatting."
)


# ── Wake-word detection ───────────────────────────────────────────────────────
# These patterns tell Max the person is talking TO him specifically.
_WAKE_PATTERNS = [
    r"\bmaquina\b", r"\bmaquinas\b", r"\bmáquina\b",
    r"\bmx\b",
    r"\bmax\b",
    r"\bchamba\b",
    r"\bchambing\b",
    r"\bchambo\b",
    r"\bla maquina\b",
    r"\bchambing machine\b",
    r"\bchambing max\b",
]
_WAKE_RE = re.compile("|".join(_WAKE_PATTERNS), re.IGNORECASE)


def has_wake_word(text: str) -> bool:
    """Return True if any Max wake-word appears in the transcription."""
    t = text.lower()
    for a, b in [("á","a"),("é","e"),("í","i"),("ó","o"),("ú","u"),("ñ","n")]:
        t = t.replace(a, b)
    return bool(_WAKE_RE.search(t))


class Agent(ABC):
    @abstractmethod
    def chat(self, message: str) -> str:
        """Send a message, get a response. Maintains conversation history."""
        ...

    @abstractmethod
    def chat_stream(self, message: str) -> Iterator[str]:
        """Stream response tokens. Maintains conversation history."""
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

    def chat_stream(self, message: str) -> Iterator[str]:
        """Stream response tokens from Ollama. Yields str chunks as they arrive."""
        self._history.append({"role": "user", "content": message})
        payload = json.dumps({
            "model":    self.model,
            "messages": self._history,
            "stream":   True,
        }).encode()
        req = urllib.request.Request(
            f"{self.host}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        full_reply = ""
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                for raw_line in resp:
                    line = raw_line.strip()
                    if not line:
                        continue
                    chunk = json.loads(line)
                    token = chunk.get("message", {}).get("content", "")
                    if token:
                        full_reply += token
                        yield token
                    if chunk.get("done"):
                        break
        except Exception as e:
            yield f"(agent error: {e})"
        finally:
            if full_reply:
                self._history.append({"role": "assistant", "content": full_reply})

    def chat(self, message: str) -> str:
        """Non-streaming convenience wrapper around chat_stream."""
        return "".join(self.chat_stream(message))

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

    def chat_stream(self, message: str) -> Iterator[str]:
        yield self.chat(message)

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
