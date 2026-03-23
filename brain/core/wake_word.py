# core/wake_word.py — shared wake-word detection
#
# Max responds to: maquina, max, mx, chamba, chambing, chambo, etc.

from __future__ import annotations
import re

WAKE_PATTERNS = [
    r"\bmaquina\b", r"\bmaquinas\b", r"\bmáquina\b",
    r"\bmx\b", r"\bmax\b",
    r"\bchamba\b", r"\bchambing\b", r"\bchambo\b",
    r"\bla maquina\b", r"\bchambing machine\b",
]

_WAKE_RE = re.compile("|".join(WAKE_PATTERNS), re.IGNORECASE)


def has_wake_word(text: str) -> bool:
    """True if text contains any of Max's wake words."""
    t = text.lower()
    for a, b in [("á","a"),("é","e"),("í","i"),("ó","o"),("ú","u"),("ñ","n")]:
        t = t.replace(a, b)
    return bool(_WAKE_RE.search(t))
