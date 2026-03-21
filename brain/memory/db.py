# memory/db.py — Max's persistent memory (SQLite)
#
# Replaces host/mic_monitor/knowledge.py (JSON-backed) with a proper database.
# Same context_for() API — existing LLM integration works unchanged.
#
# Everything Max knows lives here across reboots.
# 256GB SD card: effectively unlimited for Max's use case.

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from interfaces.memory import IMemory


class MaxMemory(IMemory):
    """SQLite-backed persistent memory for Max.

    Thread-safe: all public methods acquire _lock before touching the DB.
    """

    def __init__(self, db_path: str):
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._apply_schema()
        print(f"[memory] opened {path}")

    def _apply_schema(self):
        schema_path = Path(__file__).parent / "schema.sql"
        schema = schema_path.read_text()
        with self._lock:
            self._conn.executescript(schema)
            self._conn.commit()

    # ── Speakers ──────────────────────────────────────────────────────────────

    def enroll_speaker(self, name: str) -> int:
        """Insert speaker if not exists. Returns speaker id."""
        now = _now()
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO speakers (name, enrolled_at) VALUES (?, ?)",
                (name, now),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT id FROM speakers WHERE name = ?", (name,)
            ).fetchone()
        return row["id"]

    def list_speakers(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT name FROM speakers ORDER BY name"
            ).fetchall()
        return [r["name"] for r in rows]

    def forget_speaker(self, name: str) -> bool:
        """Remove speaker and all their data. Returns True if they existed."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM speakers WHERE name = ?", (name,)
            ).fetchone()
            if not row:
                return False
            sid = row["id"]
            self._conn.execute("DELETE FROM preferences WHERE speaker_id = ?", (sid,))
            self._conn.execute(
                "UPDATE conversations SET speaker_id = NULL WHERE speaker_id = ?", (sid,)
            )
            self._conn.execute("DELETE FROM speakers WHERE id = ?", (sid,))
            self._conn.commit()
        return True

    # ── Conversations ─────────────────────────────────────────────────────────

    def log_message(
        self,
        role: str,
        text: str,
        lang: str = "en",
        speaker_name: str | None = None,
    ) -> None:
        """Append a message to the conversation log."""
        speaker_id = None
        if speaker_name:
            speaker_id = self.enroll_speaker(speaker_name)
        with self._lock:
            self._conn.execute(
                """INSERT INTO conversations (timestamp, speaker_id, role, text, language)
                   VALUES (?, ?, ?, ?, ?)""",
                (_now(), speaker_id, role, text, lang),
            )
            self._conn.commit()

    def get_history(self, limit: int = 20) -> list[dict]:
        """Return recent conversation turns, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                """SELECT c.role, c.text, c.language, s.name AS speaker
                   FROM conversations c
                   LEFT JOIN speakers s ON c.speaker_id = s.id
                   ORDER BY c.id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    # ── Facts ─────────────────────────────────────────────────────────────────

    def set_fact(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO facts (key, value) VALUES (?, ?)",
                (key, value),
            )
            self._conn.commit()

    def get_facts(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM facts").fetchall()
        return {r["key"]: r["value"] for r in rows}

    # ── Preferences ───────────────────────────────────────────────────────────

    def set_preference(self, speaker_name: str, key: str, value: str) -> None:
        speaker_id = self.enroll_speaker(speaker_name)
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO preferences (speaker_id, key, value) VALUES (?, ?, ?)",
                (speaker_id, key, value),
            )
            self._conn.commit()

    def get_preferences(self, speaker_name: str) -> dict[str, str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM speakers WHERE name = ?", (speaker_name,)
            ).fetchone()
            if not row:
                return {}
            rows = self._conn.execute(
                "SELECT key, value FROM preferences WHERE speaker_id = ?", (row["id"],)
            ).fetchall()
        return {r["key"]: r["value"] for r in rows}

    # ── Spatial maps ──────────────────────────────────────────────────────────

    def save_map(self, data: dict, location: str | None = None) -> None:
        import json
        with self._lock:
            self._conn.execute(
                "INSERT INTO spatial_maps (captured_at, location, data) VALUES (?, ?, ?)",
                (_now(), location, json.dumps(data)),
            )
            self._conn.commit()

    # ── Context builder (for LLM system prompt) ───────────────────────────────

    def context_for(self, speaker_name: str | None = None) -> str:
        """Build a compact context string injected into the LLM system prompt."""
        parts: list[str] = []

        facts = self.get_facts()
        if facts:
            parts.append("== Max ecosystem ==")
            for k, v in facts.items():
                parts.append(f"  {k}: {v}")

        speakers = self.list_speakers()
        if speakers:
            parts.append(f"\n== Known people: {', '.join(speakers)} ==")

        if speaker_name:
            prefs = self.get_preferences(speaker_name)
            parts.append(f"\n== Current speaker: {speaker_name} ==")
            for k, v in prefs.items():
                parts.append(f"  {k}: {v}")

        return "\n".join(parts)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
