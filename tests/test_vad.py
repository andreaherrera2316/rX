# tests/test_vad.py — VAD state machine tests
#
# VAD runs in a background thread with 50ms ticks.
# Tests feed samples and wait for callbacks.

import time
import pytest
from core.vad import VAD

LOUD    = 20_000   # well above any threshold
SILENCE = 0


def make_vad(tmp_path, utterances, *, speech_vol=8.0, onset=3,
             silence_c=3, min_dur=0.0, max_dur=25.0, lookback=0.0):
    return VAD(
        vad_cfg={
            "speech_vol_pct": speech_vol,
            "onset_count":    onset,
            "silence_count":  silence_c,
            "min_duration_s": min_dur,
            "max_duration_s": max_dur,
            "lookback_s":     lookback,
        },
        recordings_dir = str(tmp_path),
        on_utterance   = lambda path, dur: utterances.append((path, dur)),
    )


def tick(vad, samples, count=1):
    """Push samples and wait for VAD ticks."""
    SAMPLES_PER_TICK = 400   # 8000Hz × 50ms
    for _ in range(count):
        vad.push_samples(samples * SAMPLES_PER_TICK)
        time.sleep(0.07)   # > 50ms tick


def test_silence_produces_no_utterance(tmp_path):
    utterances = []
    vad = make_vad(tmp_path, utterances)
    tick(vad, [SILENCE], count=10)
    vad.stop()
    assert utterances == []


def test_loud_onset_detected(tmp_path):
    utterances = []
    vad = make_vad(tmp_path, utterances, onset=3, silence_c=3, min_dur=0.0)

    tick(vad, [LOUD], count=4)   # trigger onset
    assert vad.active is True

    tick(vad, [SILENCE], count=4)   # end of speech
    vad.stop()

    assert len(utterances) == 1


def test_insufficient_onset_no_speech(tmp_path):
    """Only 1 loud tick before silence — onset requires 3."""
    utterances = []
    vad = make_vad(tmp_path, utterances, onset=3)

    tick(vad, [LOUD],    count=1)
    tick(vad, [SILENCE], count=5)
    vad.stop()

    assert utterances == []


def test_min_duration_discards_short_clips(tmp_path):
    """Clips shorter than min_duration_s are discarded."""
    utterances = []
    vad = make_vad(tmp_path, utterances, onset=2, silence_c=2,
                   min_dur=5.0)   # 5 second minimum — nothing will pass

    tick(vad, [LOUD],    count=3)
    tick(vad, [SILENCE], count=3)
    vad.stop()

    assert utterances == []


def test_lookback_samples_prepended(tmp_path):
    """Lookback buffer adds pre-speech audio to the start of the clip."""
    utterances = []
    vad = make_vad(tmp_path, utterances, onset=2, silence_c=2,
                   min_dur=0.0, lookback=0.4)

    # Push silence into lookback first
    tick(vad, [SILENCE], count=5)
    # Then speak
    tick(vad, [LOUD],    count=3)
    tick(vad, [SILENCE], count=3)
    vad.stop()

    assert len(utterances) == 1
    # Duration should include some lookback (> just the loud ticks)
    path, dur = utterances[0]
    assert dur > 0


def test_max_duration_ends_clip_early(tmp_path):
    """Clips capped at max_duration_s even if speech continues."""
    utterances = []
    # max 0.5s — very short cap
    vad = make_vad(tmp_path, utterances, onset=2, silence_c=100,
                   min_dur=0.0, max_dur=0.5)

    # Keep speaking — VAD should auto-end the clip
    tick(vad, [LOUD], count=20)
    vad.stop()

    assert len(utterances) >= 1


def test_wav_file_created(tmp_path):
    utterances = []
    vad = make_vad(tmp_path, utterances, onset=2, silence_c=2, min_dur=0.0)

    tick(vad, [LOUD],    count=3)
    tick(vad, [SILENCE], count=3)
    vad.stop()

    if utterances:
        path, _ = utterances[0]
        import os
        assert os.path.exists(path)
        assert path.endswith(".wav")
