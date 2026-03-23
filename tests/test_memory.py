# tests/test_memory.py — SQLite memory tests
#
# Uses a real SQLite DB in a tmp_path (not :memory:) so file paths work.
# No mocks — this tests the actual implementation.

import pytest
from memory.db import MaxMemory


@pytest.fixture
def mem(tmp_path):
    return MaxMemory(str(tmp_path / "test.db"))


def test_enroll_and_list_speakers(mem):
    mem.enroll_speaker("Andy")
    mem.enroll_speaker("Andrea")
    speakers = mem.list_speakers()
    assert "Andy"   in speakers
    assert "Andrea" in speakers


def test_enroll_idempotent(mem):
    id1 = mem.enroll_speaker("Andy")
    id2 = mem.enroll_speaker("Andy")
    assert id1 == id2
    assert mem.list_speakers().count("Andy") == 1


def test_forget_speaker(mem):
    mem.enroll_speaker("Andy")
    removed = mem.forget_speaker("Andy")
    assert removed is True
    assert "Andy" not in mem.list_speakers()


def test_forget_nonexistent_returns_false(mem):
    assert mem.forget_speaker("nobody") is False


def test_log_and_get_history(mem):
    mem.log_message("Andy", "hey max", "en")
    mem.log_message("max",  "hey Andy", "en")
    history = mem.get_history(limit=10)
    assert len(history) == 2
    assert history[0]["role"] == "Andy"
    assert history[1]["role"] == "max"


def test_get_history_limit(mem):
    for i in range(10):
        mem.log_message("Andy", f"message {i}")
    history = mem.get_history(limit=3)
    assert len(history) == 3


def test_history_oldest_first(mem):
    mem.log_message("Andy", "first")
    mem.log_message("Andy", "second")
    history = mem.get_history()
    assert history[0]["text"] == "first"
    assert history[1]["text"] == "second"


def test_set_and_get_facts(mem):
    mem.set_fact("location", "workshop")
    mem.set_fact("owner",    "Andy")
    facts = mem.get_facts()
    assert facts["location"] == "workshop"
    assert facts["owner"]    == "Andy"


def test_set_fact_overwrites(mem):
    mem.set_fact("mood", "happy")
    mem.set_fact("mood", "sassy")
    assert mem.get_facts()["mood"] == "sassy"


def test_set_and_get_preferences(mem):
    mem.set_preference("Andy", "lang", "es")
    mem.set_preference("Andy", "topic", "robotics")
    prefs = mem.get_preferences("Andy")
    assert prefs["lang"]  == "es"
    assert prefs["topic"] == "robotics"


def test_preferences_unknown_speaker_returns_empty(mem):
    assert mem.get_preferences("nobody") == {}


def test_forget_speaker_removes_preferences(mem):
    mem.enroll_speaker("Andy")
    mem.set_preference("Andy", "lang", "es")
    mem.forget_speaker("Andy")
    assert mem.get_preferences("Andy") == {}


def test_context_for_includes_facts(mem):
    mem.set_fact("location", "workshop")
    ctx = mem.context_for()
    assert "location" in ctx
    assert "workshop" in ctx


def test_context_for_includes_speaker(mem):
    mem.enroll_speaker("Andy")
    mem.set_preference("Andy", "lang", "es")
    ctx = mem.context_for("Andy")
    assert "Andy" in ctx
    assert "lang" in ctx


def test_context_for_no_speaker(mem):
    mem.set_fact("owner", "Andy")
    ctx = mem.context_for(None)
    assert "owner" in ctx
    assert "Andy"  in ctx


# ── Roles & Permissions ────────────────────────────────────────────────────

def test_default_role_is_guest(mem):
    mem.enroll_speaker("Stranger")
    assert mem.get_role("Stranger") == "guest"


def test_set_and_get_role(mem):
    mem.enroll_speaker("Andy")
    mem.set_role("Andy", "owner")
    assert mem.get_role("Andy") == "owner"


def test_set_role_invalid_raises(mem):
    mem.enroll_speaker("Andy")
    with pytest.raises(ValueError):
        mem.set_role("Andy", "admin")


def test_get_role_unknown_returns_guest(mem):
    assert mem.get_role("nobody") == "guest"


def test_preferred_lang(mem):
    mem.enroll_speaker("Andrea")
    mem.set_preferred_lang("Andrea", "pt")
    info = mem.get_speaker_info("Andrea")
    assert info["preferred_lang"] == "pt"


def test_speaker_info_full(mem):
    mem.enroll_speaker("Andy")
    mem.set_role("Andy", "owner")
    mem.set_preferred_lang("Andy", "es")
    mem.set_preference("Andy", "topic", "robotics")
    info = mem.get_speaker_info("Andy")
    assert info["name"] == "Andy"
    assert info["role"] == "owner"
    assert info["preferred_lang"] == "es"
    assert info["preferences"]["topic"] == "robotics"


def test_speaker_info_unknown_returns_none(mem):
    assert mem.get_speaker_info("nobody") is None


def test_context_includes_role(mem):
    mem.enroll_speaker("Andy")
    mem.set_role("Andy", "owner")
    ctx = mem.context_for("Andy")
    assert "owner" in ctx


def test_context_lists_people_with_roles(mem):
    mem.enroll_speaker("Andy")
    mem.set_role("Andy", "owner")
    mem.enroll_speaker("Andrea")
    ctx = mem.context_for()
    assert "Andy (owner)" in ctx
    assert "Andrea (guest)" in ctx


def test_forget_speaker_clears_role(mem):
    mem.enroll_speaker("Andy")
    mem.set_role("Andy", "owner")
    mem.forget_speaker("Andy")
    assert mem.get_role("Andy") == "guest"
    assert mem.get_speaker_info("Andy") is None
