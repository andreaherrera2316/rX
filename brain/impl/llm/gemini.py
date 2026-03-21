# impl/llm/gemini.py — Google Gemini LLM implementation
#
# Implements ILLM using the Gemini API (google-generativeai SDK).
# Drop-in replacement for OllamaLLM — same interface, same system prompt.
#
# Config (config.json):
#   "llm": { "provider": "gemini", "model": "gemini-2.0-flash", "api_key": "..." }
#   or set GEMINI_API_KEY env var.

from __future__ import annotations

import os
from typing import Iterator

from interfaces.llm import ILLM

# Reuse the same system prompt / personality from ollama.py
from impl.llm.ollama import SYSTEM_PROMPT

_SDK_AVAILABLE = False
try:
    import google.generativeai as genai
    _SDK_AVAILABLE = True
except ImportError:
    pass


class GeminiLLM(ILLM):
    """
    Gemini LLM via google-generativeai SDK.
    Maintains a chat session for conversation history.
    """

    def __init__(
        self,
        model:   str = "gemini-2.0-flash",
        api_key: str = "",
    ):
        self._model_name = model
        self._api_key    = api_key or os.getenv("GEMINI_API_KEY", "")
        self._context    = ""
        self._history: list[dict] = []   # [{role, parts}] for genai SDK
        self._chat = None                # genai.ChatSession, created lazily

    # ── ILLM interface ────────────────────────────────────────────────────────

    def set_context(self, context: str) -> None:
        self._context = context
        self._chat = None   # rebuild chat on next message (new system prompt)

    def reset(self) -> None:
        self._history = []
        self._chat    = None

    def chat_stream(self, message: str) -> Iterator[str]:
        if not _SDK_AVAILABLE:
            yield "(google-generativeai not installed — pip install google-generativeai)"
            return
        if not self._api_key:
            yield "(GEMINI_API_KEY not set)"
            return

        try:
            chat = self._get_chat()
            response = chat.send_message(message, stream=True)
            full = ""
            for chunk in response:
                token = chunk.text or ""
                if token:
                    full += token
                    yield token
        except Exception as e:
            yield f"(gemini error: {e})"

    def is_available(self) -> bool:
        if not _SDK_AVAILABLE:
            return False
        if not self._api_key:
            return False
        try:
            genai.configure(api_key=self._api_key)
            # Light check — just list models (fast, no inference)
            next(iter(genai.list_models()), None)
            return True
        except Exception:
            return False

    # ── Internal ──────────────────────────────────────────────────────────────

    def _system_prompt(self) -> str:
        if self._context:
            return SYSTEM_PROMPT + "\n\n" + self._context
        return SYSTEM_PROMPT

    def _get_chat(self):
        """Return (or rebuild) the active chat session."""
        if self._chat is not None:
            return self._chat

        genai.configure(api_key=self._api_key)
        model = genai.GenerativeModel(
            model_name=self._model_name,
            system_instruction=self._system_prompt(),
        )
        # Restore history if any
        self._chat = model.start_chat(history=self._history)
        return self._chat


def get_gemini_llm(
    model:   str = "gemini-2.0-flash",
    api_key: str = "",
) -> ILLM:
    llm = GeminiLLM(model=model, api_key=api_key)
    if llm.is_available():
        print(f"[llm] Gemini ready — {model}")
        return llm
    print("[llm] Gemini not available — check GEMINI_API_KEY")
    from impl.llm.ollama import NullLLM
    return NullLLM()
