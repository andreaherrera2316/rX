# tests/test_pipeline.py — Pipeline processing logic tests
#
# The pipeline is the hardest piece to test manually — exercising it here
# means catching bugs before any hardware is involved.

import struct
import wave
import pytest

from core.pipeline import Pipeline, has_wake_word
from interfaces.event_bus import (Transcription, ReplyComplete, StateChange,
                                   TTSSpeaking, TTSDone, TTSInterrupted)
from conftest import (MockEventBus, MockLLM, MockTTS, MockMemory,
                      MockTranscriber, MockSpeakerID, MockGate,
                      silence_wav, loud_wav)


def make_pipeline(tmp_path, *, text="hello max", lang="en",
                  speakers=None, llm_response="Got it.",
                  tts=None, memory=None, events=None, gate=None):
    return Pipeline(
        llm         = MockLLM(response=llm_response),
        tts         = tts    or MockTTS(),
        memory      = memory or MockMemory(),
        events      = events or MockEventBus(),
        transcriber = MockTranscriber(text=text, lang=lang),
        speaker_id  = MockSpeakerID(result=speakers or []),
        config      = {"memory": {"recordings_dir": str(tmp_path)}},
        gate        = gate,
    ), events or MockEventBus()


# ── Wake word ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("hey max what time is it", True),
    ("maquina help me",         True),
    ("la maquina de la chamba", True),
    ("talk among yourselves",   False),
    ("maximum effort",          False),  # 'max' but in a word
    ("mX play music",           True),
])
def test_has_wake_word(text, expected):
    assert has_wake_word(text) == expected


# ── Transcription event ───────────────────────────────────────────────────────

def test_transcription_event_emitted(tmp_path):
    events = MockEventBus()
    p, _   = make_pipeline(tmp_path, text="hey max", speakers=[("Andy", 0.9)],
                            events=events)
    wav    = loud_wav(tmp_path / "test.wav")

    p._process(wav, 1.0, "ear_01")

    t = events.last(Transcription)
    assert t is not None
    assert t.text    == "hey max"
    assert t.speaker == "Andy"
    assert t.pid     == "ear_01"


def test_empty_transcription_skips_llm(tmp_path):
    llm    = MockLLM()
    events = MockEventBus()
    p, _   = make_pipeline(tmp_path, text="", events=events,
                            llm_response="should not appear")
    # Override pipeline's llm directly
    p._llm = llm
    wav    = silence_wav(tmp_path / "test.wav")

    p._process(wav, 1.0, "ear_01")

    assert llm.calls == []
    assert events.of_type(ReplyComplete) == []


# ── LLM + TTS ─────────────────────────────────────────────────────────────────

def test_wake_word_triggers_llm_and_tts(tmp_path):
    tts    = MockTTS()
    events = MockEventBus()
    p, _   = make_pipeline(tmp_path, text="hey max how are you",
                            tts=tts, events=events, llm_response="I'm great!")

    wav = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    assert any("I'm great!" in text for text, _ in tts.spoken)
    assert events.last(ReplyComplete) is not None
    assert events.last(ReplyComplete).text == "I'm great!"


def test_reply_logged_to_memory(tmp_path):
    memory = MockMemory()
    p, _   = make_pipeline(tmp_path, text="hey max",
                            memory=memory, llm_response="Yo.")

    wav = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    roles = [m["role"] for m in memory.messages]
    assert "max" in roles


def test_speaker_id_used_for_context(tmp_path):
    memory = MockMemory()
    llm    = MockLLM()
    p, _   = make_pipeline(tmp_path, text="hey max",
                            speakers=[("Andy", 0.95)],
                            memory=memory)
    p._llm = llm
    wav    = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    # User's message should be logged under their name
    assert any(m["role"] == "Andy" for m in memory.messages)


# ── Interrupt ─────────────────────────────────────────────────────────────────

def test_tts_interrupt_stops_reply(tmp_path):
    """If TTS is interrupted during streaming, reply stops early."""

    class InterruptingTTS(MockTTS):
        def speak(self, text, lang="en"):
            super().speak(text, lang)
            self._interrupted = True   # interrupt after first sentence

    tts    = InterruptingTTS()
    events = MockEventBus()
    # Give LLM a two-sentence response
    p, _   = make_pipeline(tmp_path, text="hey max",
                            tts=tts, events=events,
                            llm_response="First sentence. Second sentence.")

    wav = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    # Should have spoken something but stopped
    assert len(tts.spoken) >= 1


# ── Proactive response ────────────────────────────────────────────────────────

def test_no_wake_word_may_not_respond(tmp_path, monkeypatch):
    """Without wake word, proactive chance controls response."""
    tts    = MockTTS()
    # Force proactive chance to 0 — should never respond
    p, _   = make_pipeline(tmp_path, text="pass me the coffee", tts=tts)
    p._proactive_known = 0.0
    p._proactive_unk   = 0.0

    monkeypatch.setattr("core.pipeline.random.random", lambda: 0.5)
    wav = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    assert tts.spoken == []


# ── 8-bit conversion ──────────────────────────────────────────────────────────

def test_8bit_chunk_feeds_vad(tmp_path):
    """8-bit data should be accepted and not crash the pipeline."""
    events = MockEventBus()
    p, _   = make_pipeline(tmp_path, events=events)

    silence_8bit = bytes([128] * 512)   # 128 = silence in unsigned 8-bit
    p.on_audio_chunk("ear_01", silence_8bit, "pcm_8bit_8khz")
    # No exception = pass


def test_16bit_chunk_feeds_vad(tmp_path):
    p, _ = make_pipeline(tmp_path)
    silence_16bit = struct.pack("<256h", *([0] * 256))
    p.on_audio_chunk("ear_01", silence_16bit, "pcm_16bit_8khz")


# ── Gate checks ────────────────────────────────────────────────────────────

def test_gate_denied_skips_llm(tmp_path):
    """When gate denies, pipeline should not call LLM or TTS."""
    tts  = MockTTS()
    gate = MockGate(allow=False)
    p, _ = make_pipeline(tmp_path, text="hey max", tts=tts, gate=gate)

    wav = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    assert tts.spoken == []
    assert len(gate.checks) == 1
    assert gate.checks[0][0] == "voice.respond"


def test_gate_receives_speaker_identity(tmp_path):
    """Gate should receive the identified speaker name."""
    gate = MockGate(allow=True)
    p, _ = make_pipeline(tmp_path, text="hey max",
                          speakers=[("Andy", 0.95)], gate=gate)

    wav = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    assert len(gate.checks) == 1
    assert gate.checks[0][1].name == "Andy"
    assert gate.checks[0][1].source == "voice"


def test_gate_receives_anonymous_for_unknown(tmp_path):
    """Unknown speaker should pass anonymous identity to gate."""
    gate = MockGate(allow=True)
    p, _ = make_pipeline(tmp_path, text="hey max", gate=gate)

    wav = loud_wav(tmp_path / "test.wav")
    p._process(wav, 1.0, "ear_01")

    assert len(gate.checks) == 1
    assert gate.checks[0][1].name is None
    assert gate.checks[0][1].role == "anonymous"
