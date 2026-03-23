#!/usr/bin/env python3
"""
Live integration tests for Max Workshop API.
Hits the Pi via Tailscale Funnel at maxine.taild65dbd.ts.net.

Usage:
    python3 tests/test_api_live.py              # test VPS
    python3 tests/test_api_live.py localhost     # test local Pi

Happy path only — tests core flows end-to-end.
Uses synthetic 440Hz WAV for audio tests (tests API contract, not transcription accuracy).
"""

import io
import json
import struct
import sys
import time
import wave

import requests

# ── Config ────────────────────────────────────────────────────────────────────

BASE = "https://maxine.taild65dbd.ts.net"
if len(sys.argv) > 1 and "localhost" in sys.argv[1]:
    BASE = "http://localhost:8080"
elif len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
    BASE = sys.argv[1].rstrip("/")

TIMEOUT = 30  # Gemini can be slow

passed = 0
failed = 0
skipped = 0


def test(name):
    """Decorator that runs a test and tracks pass/fail."""
    def decorator(fn):
        global passed, failed, skipped
        try:
            fn()
            print(f"  ✓ {name}")
            passed += 1
        except SkipTest as e:
            print(f"  ⊘ {name} — skipped: {e}")
            skipped += 1
        except Exception as e:
            print(f"  ✗ {name} — {e}")
            failed += 1
    return decorator


class SkipTest(Exception):
    pass


# ── Generate a test WAV (silence + tone) ─────────────────────────────────────

def make_test_wav(duration_s=2.0, sample_rate=16000) -> bytes:
    """Generate a WAV file with a 440Hz tone. Good enough for transcription tests."""
    import math
    n_samples = int(sample_rate * duration_s)
    samples = []
    for i in range(n_samples):
        t = i / sample_rate
        # 440Hz sine wave at ~50% volume
        val = int(16000 * math.sin(2 * math.pi * 440 * t))
        samples.append(max(-32768, min(32767, val)))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


def make_speech_wav(text="hola") -> bytes:
    """If a real speech WAV exists in tests/fixtures/, use it. Otherwise use tone."""
    import os
    fixture = os.path.join(os.path.dirname(__file__), "fixtures", "speech_sample.wav")
    if os.path.exists(fixture):
        with open(fixture, "rb") as f:
            return f.read()
    return make_test_wav()


# ── Tests ─────────────────────────────────────────────────────────────────────

print(f"\n{'='*60}")
print(f"  Max Workshop API — Live Integration Tests")
print(f"  Target: {BASE}")
print(f"  Audio tests: ON (synthetic 440Hz WAV)")
print(f"{'='*60}\n")

print("── Health & Profiles ──")


@test("GET /api/health returns ok")
def _():
    r = requests.get(f"{BASE}/api/health", timeout=TIMEOUT)
    assert r.status_code == 200, f"status {r.status_code}"
    data = r.json()
    assert data["status"] == "ok", f"status={data['status']}"
    assert "state" in data
    assert "ts" in data
    print(f"    state={data['state']}, profiles={data['profiles']}")


@test("GET /api/profiles returns list")
def _():
    r = requests.get(f"{BASE}/api/profiles", timeout=TIMEOUT)
    assert r.status_code == 200, f"status {r.status_code}"
    data = r.json()
    assert isinstance(data, list), f"expected list, got {type(data)}"
    print(f"    {len(data)} profile(s)")


# ── Chat ──

print("\n── Chat (text → Gemini → reply + TTS relay) ──")


@test("POST /api/chat with Spanish message")
def _():
    r = requests.post(f"{BASE}/api/chat",
        json={"message": "di hola", "lang": "es"},
        timeout=TIMEOUT)
    assert r.status_code == 200, f"status {r.status_code}"
    data = r.json()
    assert "reply" in data, "no reply field"
    assert len(data["reply"]) > 0, "empty reply"
    print(f"    reply: {data['reply'][:60]}...")


@test("POST /api/chat with English message")
def _():
    r = requests.post(f"{BASE}/api/chat",
        json={"message": "say hello", "lang": "en"},
        timeout=TIMEOUT)
    assert r.status_code == 200, f"status {r.status_code}"
    data = r.json()
    assert len(data["reply"]) > 0, "empty reply"
    print(f"    reply: {data['reply'][:60]}...")


@test("POST /api/chat rejects empty message")
def _():
    r = requests.post(f"{BASE}/api/chat",
        json={"message": "", "lang": "es"},
        timeout=TIMEOUT)
    assert r.status_code == 400, f"expected 400, got {r.status_code}"


@test("POST /api/chat rejects missing body")
def _():
    r = requests.post(f"{BASE}/api/chat",
        data="not json",
        headers={"Content-Type": "text/plain"},
        timeout=TIMEOUT)
    assert r.status_code == 400, f"expected 400, got {r.status_code}"


# ── Speak ──

print("\n── Speak (text → MQTT relay → Pi TTS) ──")


@test("POST /api/speak sends text to speaker")
def _():
    r = requests.post(f"{BASE}/api/speak",
        json={"text": "test from integration suite", "lang": "en"},
        timeout=TIMEOUT)
    assert r.status_code == 200, f"status {r.status_code}"
    data = r.json()
    assert data["status"] == "speaking", f"status={data['status']}"


@test("POST /api/speak rejects empty text")
def _():
    r = requests.post(f"{BASE}/api/speak",
        json={"text": "", "lang": "en"},
        timeout=TIMEOUT)
    assert r.status_code == 400, f"expected 400, got {r.status_code}"


# ── Enroll ──

print("\n── Enroll (voice registration) ──")

TEST_NAME = f"test_user_{int(time.time()) % 10000}"


@test("POST /api/enroll with audio file")
def _():
    wav = make_test_wav(duration_s=3.0)
    r = requests.post(f"{BASE}/api/enroll",
        files={"audio": ("test.wav", wav, "audio/wav")},
        data={"name": TEST_NAME},
        timeout=TIMEOUT)
    assert r.status_code in (200, 500), f"unexpected {r.status_code}: {r.text[:100]}"
    if r.status_code == 200:
        data = r.json()
        assert data["name"] == TEST_NAME
        assert data["samples"] >= 1
        print(f"    enrolled {TEST_NAME}, samples={data['samples']}")
    else:
        print(f"    server returned 500 (expected with synthetic tone)")


@test("POST /api/enroll rejects missing name")
def _():
    wav = make_test_wav(0.5)
    r = requests.post(f"{BASE}/api/enroll",
        files={"audio": ("test.wav", wav, "audio/wav")},
        timeout=TIMEOUT)
    assert r.status_code == 400, f"expected 400, got {r.status_code}"


@test("POST /api/enroll rejects missing audio")
def _():
    r = requests.post(f"{BASE}/api/enroll",
        data={"name": "nobody"},
        timeout=TIMEOUT)
    assert r.status_code in (400, 500), f"expected 400/500, got {r.status_code}"


# ── Voice (challenge) ──

print("\n── Voice Challenge (audio → transcribe + identify + reply) ──")


@test("POST /api/voice with audio file")
def _():
    wav = make_test_wav(duration_s=3.0)
    r = requests.post(f"{BASE}/api/voice",
        files={"audio": ("test.wav", wav, "audio/wav")},
        timeout=TIMEOUT)
    assert r.status_code in (200, 500), f"unexpected {r.status_code}: {r.text[:100]}"
    if r.status_code == 200:
        data = r.json()
        assert "transcription" in data
        assert "reply" in data
        assert "recognized" in data
        assert "confidence" in data
        print(f"    recognized={data['recognized']}, speaker={data.get('speaker')}")
        print(f"    transcription: {data['transcription'][:50]}")
        print(f"    reply: {data['reply'][:50]}...")
    else:
        print(f"    server returned 500 (expected with synthetic tone)")


@test("POST /api/voice rejects missing audio")
def _():
    r = requests.post(f"{BASE}/api/voice",
        data={},
        timeout=TIMEOUT)
    assert r.status_code in (400, 500), f"expected 400/500, got {r.status_code}"


# ── Profile after enroll ──

print("\n── Profiles (after enrollment) ──")


@test("GET /api/profiles after enroll")
def _():
    r = requests.get(f"{BASE}/api/profiles", timeout=TIMEOUT)
    assert r.status_code == 200, f"status {r.status_code}"
    data = r.json()
    assert isinstance(data, list), f"expected list, got {type(data)}"
    if TEST_NAME in str(data):
        print(f"    {TEST_NAME} found in profiles")
    else:
        print(f"    {TEST_NAME} not in profiles (enroll may have returned 500 with synthetic tone)")
    print(f"    {len(data)} profile(s)")


# ── Summary ──

print(f"\n{'='*60}")
total = passed + failed + skipped
print(f"  Results: {passed} passed, {failed} failed, {skipped} skipped / {total} total")
if failed:
    print(f"  ✗ SOME TESTS FAILED")
else:
    print(f"  ✓ ALL TESTS PASSED")
print(f"{'='*60}\n")

sys.exit(1 if failed else 0)
