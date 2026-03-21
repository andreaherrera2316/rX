# impl/speaker/mfcc_id.py — Torch-free MFCC speaker identification
#
# Uses only numpy + scipy + soundfile (already in requirements.txt).
# Works on Pi 4 (no ARMv8.1 needed) and any server.
#
# Enrollment: save per-speaker MFCC feature vectors to disk (.npz).
# Identification: cosine similarity against enrolled profile means.
#
# Accuracy: good enough for a workshop (5+ samples recommended per person).

from __future__ import annotations

import os
from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.fft import dct
from scipy.signal import resample_poly

from interfaces.speaker_id import ISpeakerID

# ── Feature extraction constants ─────────────────────────────────────────────

SR      = 16_000   # target sample rate
N_FFT   = 512
N_MELS  = 40
N_MFCC  = 19       # drop 0th (energy), keep 1..19
WIN_S   = 0.025    # 25ms window
HOP_S   = 0.010    # 10ms hop
PRE_EMP = 0.97


def _mel_filterbank() -> np.ndarray:
    fmin, fmax = 80, 8000
    mel_min = 2595.0 * np.log10(1.0 + fmin / 700.0)
    mel_max = 2595.0 * np.log10(1.0 + fmax / 700.0)
    mels    = np.linspace(mel_min, mel_max, N_MELS + 2)
    hz      = 700.0 * (10.0 ** (mels / 2595.0) - 1.0)
    bins    = np.floor((N_FFT // 2 + 1) * hz / (SR / 2)).astype(int)
    bins    = np.clip(bins, 0, N_FFT // 2)

    fb = np.zeros((N_MELS, N_FFT // 2 + 1))
    for m in range(1, N_MELS + 1):
        lo, c, hi = bins[m-1], bins[m], bins[m+1]
        if c > lo:
            fb[m-1, lo:c] = (np.arange(lo, c) - lo) / max(c - lo, 1)
        fb[m-1, c] = 1.0
        if hi > c:
            fb[m-1, c:hi] = (hi - np.arange(c, hi)) / max(hi - c, 1)
    return fb


_MEL_FB = _mel_filterbank()   # computed once at import time


def extract_features(wav_path: str) -> np.ndarray | None:
    """
    Extract a speaker embedding from a WAV file.
    Returns a 1-D float32 array (length 2*N_MFCC) or None on error.
    """
    try:
        data, sr = sf.read(wav_path, dtype="float32", always_2d=True)
        audio = data[:, 0]

        if sr != SR:
            g     = gcd(SR, sr)
            audio = resample_poly(audio, SR // g, sr // g).astype(np.float32)

        if len(audio) < int(WIN_S * SR) * 3:
            return None   # too short

        # Pre-emphasis
        audio = np.append(audio[0], audio[1:] - PRE_EMP * audio[:-1])

        # Framing + Hamming window
        win     = int(WIN_S * SR)
        hop     = int(HOP_S * SR)
        hamming = np.hamming(win).astype(np.float32)
        frames  = [
            audio[i * hop: i * hop + win] * hamming
            for i in range((len(audio) - win) // hop + 1)
            if i * hop + win <= len(audio)
        ]
        if not frames:
            return None
        frames = np.stack(frames)   # (T, win)

        # Power spectrum → mel filterbank → log
        power   = np.abs(np.fft.rfft(frames, n=N_FFT)) ** 2          # (T, N_FFT//2+1)
        mel     = np.dot(power, _MEL_FB.T)                            # (T, N_MELS)
        log_mel = np.log(np.maximum(mel, 1e-10))

        # DCT → keep coefficients 1..N_MFCC (skip 0 = energy)
        mfccs = dct(log_mel, type=2, n=N_MFCC + 1, axis=1, norm="ortho")[:, 1:]

        # Feature vector: mean + std concatenated
        feat = np.concatenate([mfccs.mean(0), mfccs.std(0)]).astype(np.float32)
        norm = np.linalg.norm(feat)
        if norm < 1e-6:
            return None
        return feat / norm   # unit-normalised → cosine sim = dot product

    except Exception as e:
        print(f"[speaker/mfcc] feature extraction error: {e}")
        return None


# ── Speaker ID class ──────────────────────────────────────────────────────────

class MFCCSpeakerID(ISpeakerID):
    """
    Torch-free speaker identification using MFCC cosine similarity.

    Profiles stored as .npz files in profiles_dir:
        {name}.npz  →  {"samples": (N, 2*N_MFCC) float32,
                        "name": str}

    The mean of all enrolled samples is the profile embedding.
    Cosine similarity (= dot product because vectors are unit-normalised)
    is compared against `threshold`; best match wins if above threshold.
    """

    def __init__(self, profiles_dir: str = "memory/voices",
                 threshold: float = 0.80):
        self._dir       = Path(profiles_dir)
        self._threshold = threshold
        # name → mean embedding (unit-normalised)
        self._profiles: dict[str, np.ndarray] = {}
        self._counts:   dict[str, int]        = {}
        self._load()

    # ── ISpeakerID ───────────────────────────────────────────────────────────

    def enroll(self, name: str, wav_path: str) -> bool:
        feat = extract_features(wav_path)
        if feat is None:
            return False

        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f"{name}.npz"

        if path.exists():
            data    = np.load(str(path), allow_pickle=True)
            samples = list(data["samples"])
        else:
            samples = []

        samples.append(feat)
        np.savez(str(path), samples=np.stack(samples), name=name)

        mean = np.mean(np.stack(samples), axis=0).astype(np.float32)
        norm = np.linalg.norm(mean)
        self._profiles[name] = mean / max(norm, 1e-10)
        self._counts[name]   = len(samples)

        print(f"[speaker/mfcc] enrolled {name} ({len(samples)} samples)")
        return True

    def identify_all(self, wav_path: str) -> list[tuple[str | None, float]]:
        feat = extract_features(wav_path)
        if feat is None or not self._profiles:
            return [(None, 0.0)]

        scores = sorted(
            [(name, float(np.dot(feat, emb))) for name, emb in self._profiles.items()],
            key=lambda x: x[1], reverse=True,
        )

        best_name, best_score = scores[0]
        if best_score >= self._threshold:
            return scores
        return [(None, best_score)]

    def is_available(self) -> bool:
        return True   # pure numpy — always available

    # ── Helpers ──────────────────────────────────────────────────────────────

    def profiles(self) -> list[dict]:
        """Return profile metadata for the API."""
        result = []
        for name in self._profiles:
            result.append({
                "id":      name,
                "name":    name,
                "samples": self._counts.get(name, 0),
            })
        return result

    def _load(self) -> None:
        if not self._dir.exists():
            return
        for path in self._dir.glob("*.npz"):
            try:
                data    = np.load(str(path), allow_pickle=True)
                name    = str(data["name"])
                samples = data["samples"]
                mean    = np.mean(samples, axis=0).astype(np.float32)
                norm    = np.linalg.norm(mean)
                self._profiles[name] = mean / max(norm, 1e-10)
                self._counts[name]   = len(samples)
            except Exception as e:
                print(f"[speaker/mfcc] load error {path}: {e}")
        if self._profiles:
            print(f"[speaker/mfcc] loaded {len(self._profiles)} profiles: "
                  f"{', '.join(self._profiles)}")
