# core/vad.py — Voice Activity Detection
#
# Runs in a background thread. Pipeline feeds 16-bit signed samples
# via push_samples(). When a complete utterance is detected, on_utterance
# is called with the saved WAV path.
#
# State machine (50ms tick):
#   idle → onset (VAD_ONSET_COUNT consecutive loud ticks)
#        → speaking (accumulating samples)
#        → end (VAD_SILENCE_COUNT quiet ticks OR max duration exceeded)
#
# Lookback buffer prepends pre-speech audio so the first word isn't clipped.

from __future__ import annotations

import collections
import math
import os
import struct
import threading
import time
import wave
from typing import Callable

NOISE_FLOOR = 512       # amplitude gate (signed 16-bit, silence = 0)
MAX_AMP     = 16_383    # half of 32767 — vol% denominator


class VAD:
    """
    Voice Activity Detection for 16-bit signed PCM.

    Config keys (vad_cfg dict):
        speech_vol_pct   float   volume% threshold to count as speech
        onset_count      int     consecutive loud ticks → onset
        silence_count    int     consecutive quiet ticks → end
        min_duration_s   float   clips shorter than this are discarded
        max_duration_s   float   hard cap on clip length
        lookback_s       float   seconds of pre-speech audio to prepend
    """

    def __init__(
        self,
        vad_cfg:        dict,
        recordings_dir: str,
        on_utterance:   Callable[[str, float], None],
        sample_rate:    int = 8_000,
    ):
        self._speech_vol    = float(vad_cfg.get("speech_vol_pct",  8.0))
        self._onset_count   = int(  vad_cfg.get("onset_count",     3))
        self._silence_count = int(  vad_cfg.get("silence_count",   25))
        self._min_dur       = float(vad_cfg.get("min_duration_s",  0.8))
        self._max_dur       = float(vad_cfg.get("max_duration_s",  25.0))
        lookback_s          = float(vad_cfg.get("lookback_s",      0.4))

        self._sample_rate    = sample_rate
        self._recordings_dir = recordings_dir
        self._on_utterance   = on_utterance

        self._lock     = threading.Lock()
        self._recent:  collections.deque[int] = collections.deque(maxlen=64)
        self._lookback: collections.deque[int] = collections.deque(
            maxlen=int(lookback_s * sample_rate))
        self._samples: list[int] = []
        self._collecting = False
        self._vol_pct    = 0.0

        self.active   = False
        self._running = True
        self._thread  = threading.Thread(target=self._tick_loop, daemon=True)
        self._thread.start()

    def push_samples(self, samples: list[int]) -> None:
        with self._lock:
            self._recent.extend(samples)
            self._lookback.extend(samples)
            if self._collecting:
                self._samples.extend(samples)

    @property
    def vol_pct(self) -> float:
        return self._vol_pct

    def stop(self) -> None:
        self._running = False
        self._thread.join(timeout=1.0)

    def _update_vol(self) -> None:
        with self._lock:
            recent = list(self._recent)
        if not recent:
            self._vol_pct = 0.0
            return
        rms   = math.sqrt(sum(s * s for s in recent) / len(recent))
        gated = max(0.0, rms - NOISE_FLOOR)
        self._vol_pct = min(100.0, gated / MAX_AMP * 100)

    def _tick_loop(self) -> None:
        state       = "idle"
        loud_count  = 0
        quiet_count = 0

        while self._running:
            time.sleep(0.05)
            self._update_vol()

            loud = self._vol_pct >= self._speech_vol

            if state == "idle":
                if loud:
                    loud_count += 1
                    if loud_count >= self._onset_count:
                        state = "speaking"
                        quiet_count = 0
                        with self._lock:
                            self._samples    = list(self._lookback)
                            self._collecting = True
                        self.active = True
                else:
                    loud_count = 0

            elif state == "speaking":
                if loud:
                    quiet_count = 0
                else:
                    quiet_count += 1

                with self._lock:
                    dur = len(self._samples) / self._sample_rate

                if (quiet_count >= self._silence_count) or (dur >= self._max_dur):
                    state       = "idle"
                    loud_count  = quiet_count = 0
                    self.active = False
                    with self._lock:
                        self._collecting = False
                        buf = self._samples[:]
                        self._samples.clear()

                    clip_dur = len(buf) / self._sample_rate
                    if clip_dur < self._min_dur:
                        continue

                    path = self._save_wav(buf)
                    try:
                        self._on_utterance(path, clip_dur)
                    except Exception as e:
                        print(f"[vad] on_utterance error: {e}")

    def _save_wav(self, samples: list[int]) -> str:
        os.makedirs(self._recordings_dir, exist_ok=True)
        filename = f"rec_{int(time.time())}.wav"
        path     = os.path.join(self._recordings_dir, filename)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self._sample_rate)
            for s in samples:
                wf.writeframes(struct.pack("<h", max(-32768, min(32767, s))))
        return path
