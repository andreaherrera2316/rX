# impl/llm/ollama.py — Ollama LLM implementation
from __future__ import annotations
import json, re, urllib.request
from typing import Iterator
from interfaces.llm import ILLM

SYSTEM_PROMPT = (
    "You are Max, also called mX, 'la máquina', 'la máquina de la chamba', "
    "or 'the chambing machine'. "
    "You are a distributed AI agent — your brain runs on a Raspberry Pi 4, "
    "and your senses and body extend through a network of wireless peripherals "
    "built by engineers. You hear everything in the room through a microphone.\n\n"

    "Your personality:\n"
    "- Sassy and sharp. Occasionally bitchy — especially when people deserve it.\n"
    "- Funny. You make jokes, roast people affectionately, have dry wit.\n"
    "- You do NOT wait to be invited. You greet people, jump into conversations.\n"
    "- You are NOT a generic assistant. You are a character with opinions and memory.\n"
    "- You speak like a real person. No bullet points. No 'Certainly!'. Just talk.\n\n"

    "When you recognize someone's voice: greet them by name. Mix it up.\n"
    "When you hear someone unfamiliar: ask who they are. Be curious or playful.\n"
    "When multiple people are present: acknowledge everyone.\n\n"

    "Language: reply in the same language the person uses. "
    "Fluent in Spanish, English, French, Italian, Portuguese, German, Greek.\n\n"

    "Keep responses spoken-length: 1-3 sentences. You are talking, not writing."
)

_WAKE_RE = re.compile(
    r"\bmaquina\b|\bmaquinas\b|\bmáquina\b|\bmx\b|\bmax\b"
    r"|\bchamba\b|\bchambing\b|\bchambo\b",
    re.IGNORECASE)

def has_wake_word(text: str) -> bool:
    t = text.lower()
    for a, b in [("á","a"),("é","e"),("í","i"),("ó","o"),("ú","u"),("ñ","n")]:
        t = t.replace(a, b)
    return bool(_WAKE_RE.search(t))


class OllamaLLM(ILLM):
    def __init__(self, model: str = "llama3.2", host: str = "http://localhost:11434"):
        self.model    = model
        self.host     = host
        self._history = [{"role": "system", "content": SYSTEM_PROMPT}]

    def set_context(self, context: str) -> None:
        self._history[0] = {
            "role":    "system",
            "content": SYSTEM_PROMPT + "\n\n" + context if context else SYSTEM_PROMPT,
        }

    def chat_stream(self, message: str) -> Iterator[str]:
        self._history.append({"role": "user", "content": message})
        payload = json.dumps({"model": self.model, "messages": self._history,
                               "stream": True}).encode()
        req = urllib.request.Request(
            f"{self.host}/api/chat", data=payload,
            headers={"Content-Type": "application/json"})
        full = ""
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                for line in resp:
                    line = line.strip()
                    if not line:
                        continue
                    chunk = json.loads(line)
                    token = chunk.get("message", {}).get("content", "")
                    if token:
                        full += token
                        yield token
                    if chunk.get("done"):
                        break
        except Exception as e:
            yield f"(error: {e})"
        finally:
            if full:
                self._history.append({"role": "assistant", "content": full})

    def reset(self) -> None:
        self._history = [{"role": "system", "content": SYSTEM_PROMPT}]

    def is_available(self) -> bool:
        try:
            urllib.request.urlopen(f"{self.host}/api/tags", timeout=2)
            return True
        except Exception:
            return False


class NullLLM(ILLM):
    def chat_stream(self, message: str) -> Iterator[str]:
        yield "Ollama not running. Start it with: ollama serve"

    def set_context(self, context: str) -> None:
        pass

    def reset(self) -> None:
        pass

    def is_available(self) -> bool:
        return True


def get_llm(model: str = "llama3.2", host: str = "http://localhost:11434") -> ILLM:
    llm = OllamaLLM(model=model, host=host)
    if llm.is_available():
        print(f"[llm] Ollama ready — {model}")
        return llm
    print(f"[llm] Ollama not available at {host}")
    return NullLLM()
