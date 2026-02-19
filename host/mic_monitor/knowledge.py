# knowledge.py — Persistent knowledge base
#
# Two JSON files live in rX/host/knowledge/:
#   people.json  — profiles for each known person (facts, languages, notes)
#   facts.json   — general project/system facts always available to the agent
#
# Usage:
#   kb = KnowledgeBase()
#   kb.set_person("Andy", role="drone engineer", notes="loves Rust")
#   ctx = kb.context_for(speaker="Andy")   # → string injected into agent prompt

from __future__ import annotations
import json
from pathlib import Path

KB_DIR   = Path(__file__).parent.parent / "knowledge"
PEOPLE   = KB_DIR / "people.json"
FACTS    = KB_DIR / "facts.json"


class KnowledgeBase:
    def __init__(self):
        KB_DIR.mkdir(parents=True, exist_ok=True)
        self._people: dict[str, dict] = self._load(PEOPLE)
        self._facts:  dict[str, str]  = self._load(FACTS)

    # ── Persistence ──────────────────────────────────────
    def _load(self, path: Path) -> dict:
        if path.exists():
            try:
                return json.loads(path.read_text())
            except Exception:
                return {}
        return {}

    def _save(self, path: Path, data: dict):
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False))

    def reload(self):
        """Re-read both files from disk (pick up manual edits)."""
        self._people = self._load(PEOPLE)
        self._facts  = self._load(FACTS)

    # ── People ───────────────────────────────────────────
    def get_person(self, name: str) -> dict | None:
        return self._people.get(name)

    def set_person(self, name: str, **fields):
        """Add or update a person's profile. Pass key=value pairs."""
        person = self._people.setdefault(name, {})
        person.update(fields)
        self._save(PEOPLE, self._people)

    def add_note(self, name: str, note: str):
        """Append a note to a person's profile."""
        person = self._people.setdefault(name, {})
        existing = person.get("notes", "")
        person["notes"] = (existing + ". " + note).strip(". ")
        self._save(PEOPLE, self._people)

    def known_people(self) -> list[str]:
        return sorted(self._people.keys())

    # ── Facts ────────────────────────────────────────────
    def set_fact(self, key: str, value: str):
        self._facts[key] = value
        self._save(FACTS, self._facts)

    # ── Context builder ──────────────────────────────────
    def context_for(self, speaker: str | None) -> str:
        """
        Returns a compact context string to prepend to the agent system prompt.
        Includes general facts + the identified speaker's profile if known.
        """
        lines = []

        if self._facts:
            lines.append("== Project context ==")
            for k, v in self._facts.items():
                lines.append(f"  {k}: {v}")

        if speaker:
            person = self._people.get(speaker)
            if person:
                lines.append(f"\n== Current speaker: {speaker} ==")
                for k, v in person.items():
                    if isinstance(v, list):
                        lines.append(f"  {k}: {', '.join(v)}")
                    else:
                        lines.append(f"  {k}: {v}")
            else:
                lines.append(f"\n== Current speaker: {speaker} (no profile on file) ==")
        else:
            lines.append("\n== Current speaker: unknown ==")

        return "\n".join(lines)
