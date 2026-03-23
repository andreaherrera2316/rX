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
            # Migrate existing databases — add columns if missing
            cols = {r[1] for r in self._conn.execute("PRAGMA table_info(speakers)")}
            if "role" not in cols:
                self._conn.execute(
                    "ALTER TABLE speakers ADD COLUMN role TEXT NOT NULL DEFAULT 'guest'")
            if "preferred_lang" not in cols:
                self._conn.execute(
                    "ALTER TABLE speakers ADD COLUMN preferred_lang TEXT")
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

    def set_role(self, name: str, role: str) -> None:
        """Set a speaker's role: owner, trusted, or guest."""
        if role not in ("owner", "trusted", "guest"):
            raise ValueError(f"invalid role: {role}")
        sid = self.enroll_speaker(name)
        with self._lock:
            self._conn.execute(
                "UPDATE speakers SET role = ? WHERE id = ?", (role, sid))
            self._conn.commit()

    def get_role(self, name: str) -> str:
        """Get a speaker's role. Returns 'guest' if unknown."""
        with self._lock:
            row = self._conn.execute(
                "SELECT role FROM speakers WHERE name = ?", (name,)
            ).fetchone()
        return row["role"] if row else "guest"

    def set_preferred_lang(self, name: str, lang: str) -> None:
        """Set a speaker's preferred language (BCP 47 code)."""
        sid = self.enroll_speaker(name)
        with self._lock:
            self._conn.execute(
                "UPDATE speakers SET preferred_lang = ? WHERE id = ?", (lang, sid))
            self._conn.commit()

    def get_speaker_info(self, name: str) -> dict | None:
        """Return full profile for a speaker, or None if not enrolled."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id, name, role, preferred_lang, enrolled_at "
                "FROM speakers WHERE name = ?", (name,)
            ).fetchone()
        if not row:
            return None
        info = dict(row)
        info["preferences"] = self.get_preferences(name)
        return info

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

        # List known people with their roles
        with self._lock:
            rows = self._conn.execute(
                "SELECT name, role FROM speakers ORDER BY name"
            ).fetchall()
        if rows:
            people = [f"{r['name']} ({r['role']})" for r in rows]
            parts.append(f"\n== Known people: {', '.join(people)} ==")

        if speaker_name:
            info = self.get_speaker_info(speaker_name)
            if info:
                role = info.get("role", "guest")
                lang = info.get("preferred_lang")
                parts.append(f"\n== Current speaker: {speaker_name} (role: {role}) ==")
                if lang:
                    parts.append(f"  preferred language: {lang}")
                for k, v in info.get("preferences", {}).items():
                    parts.append(f"  {k}: {v}")
            else:
                parts.append(f"\n== Current speaker: {speaker_name} (unknown) ==")

        return "\n".join(parts)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
