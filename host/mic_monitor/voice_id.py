# voice_id.py — Speaker identification
#
# Uses resemblyzer to create a 256-dim "voiceprint" from a WAV file.
# Each enrolled person has their embedding saved as a .npy file.
# On identify(), the closest match above a confidence threshold is returned.
#
# Enrollment:
#   vid = VoiceID(profiles_dir)
#   vid.enroll("Andy", "path/to/sample.wav")   # ~3-10s of clean speech
#
# Identification:
#   name, confidence = vid.identify("path/to/recording.wav")
#   # confidence: 0.0–1.0 (cosine similarity). >0.75 = reliable match.

from __future__ import annotations
import os
import numpy as np
from pathlib import Path

CONFIDENCE_THRESHOLD = 0.75   # below this → "unknown"
PROFILES_DIR = Path(__file__).parent.parent / "knowledge" / "voices"


class VoiceID:
    """
    Speaker identification via voice embeddings.

    How it works:
      resemblyzer encodes any speech clip into a 256-dim vector (voiceprint).
      Identifying a speaker = finding whose stored voiceprint is most similar
      to the current clip (cosine similarity).

    Accuracy improves with longer/cleaner enrollment samples.
    Works best with ≥5 seconds of speech per person.
    """

    def __init__(self, profiles_dir: Path = PROFILES_DIR):
        self.profiles_dir = Path(profiles_dir)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self._encoder   = None   # lazy — ~500ms to load
        self._profiles: dict[str, np.ndarray] = {}
        self.last_error = ""     # set on _embed failure; read by caller for diagnostics
        self._load_profiles()

    # ── Lazy encoder load ────────────────────────────────
    def _get_encoder(self):
        if self._encoder is None:
            import warnings, os
            os.environ.setdefault("RESEMBLYZER_VERBOSITY", "0")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                from resemblyzer import VoiceEncoder
                self._encoder = VoiceEncoder()
        return self._encoder

    def _embed(self, wav_path: str) -> np.ndarray | None:
        """Return 256-dim embedding for a WAV file, or None on failure."""
        self.last_error = ""
        try:
            import warnings, wave as _wave
            from resemblyzer import preprocess_wav

            # Load the WAV manually so we control the sample rate.
            # preprocess_wav() accepts a numpy float32 array + source_sr kwarg,
            # which avoids any librosa path that might balk at 8 kHz files.
            with _wave.open(wav_path, "rb") as wf:
                sr      = wf.getframerate()
                n_chan  = wf.getnchannels()
                sw      = wf.getsampwidth()
                raw     = wf.readframes(wf.getnframes())

            dtype = np.int16 if sw == 2 else np.int32
            audio = np.frombuffer(raw, dtype=dtype).astype(np.float32)
            if n_chan > 1:
                audio = audio[::n_chan]          # keep channel 0 only
            audio /= float(np.iinfo(dtype).max)  # normalise to -1..1

            # resemblyzer expects 16 kHz; upsample with linear interpolation if needed
            TARGET_SR = 16_000
            if sr != TARGET_SR:
                n_new = int(len(audio) * TARGET_SR / sr)
                x_old = np.linspace(0.0, 1.0, len(audio))
                x_new = np.linspace(0.0, 1.0, n_new)
                audio = np.interp(x_new, x_old, audio)

            wav_proc = preprocess_wav(audio, source_sr=TARGET_SR)
            enc = self._get_encoder()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return enc.embed_utterance(wav_proc)
        except Exception as e:
            self.last_error = str(e)
            return None

    # ── Profile management ───────────────────────────────
    def _load_profiles(self):
        """Load all saved .npy voiceprints from the profiles directory."""
        self._profiles.clear()
        for f in self.profiles_dir.glob("*.npy"):
            self._profiles[f.stem] = np.load(f)

    def enroll(self, name: str, wav_path: str) -> bool:
        """
        Register a person's voice from a WAV file.
        Returns True on success.
        Tip: use ≥5 seconds of clear speech for best accuracy.
        """
        embedding = self._embed(wav_path)
        if embedding is None:
            return False
        out = self.profiles_dir / f"{name}.npy"

        # If this person already has a profile, average the embeddings
        # so multiple enrollment samples improve accuracy.
        if name in self._profiles:
            embedding = (self._profiles[name] + embedding) / 2
            embedding /= np.linalg.norm(embedding)

        np.save(out, embedding)
        self._profiles[name] = embedding
        return True

    def remove(self, name: str) -> bool:
        """Delete a person's voiceprint."""
        path = self.profiles_dir / f"{name}.npy"
        if path.exists():
            path.unlink()
            self._profiles.pop(name, None)
            return True
        return False

    def known_speakers(self) -> list[str]:
        return sorted(self._profiles.keys())

    # ── Identification ───────────────────────────────────
    def identify(self, wav_path: str) -> tuple[str | None, float]:
        """
        Identify who is speaking in a WAV file.
        Returns (name, confidence) where confidence is 0.0–1.0.
        Returns (None, 0.0) if no match above threshold or no profiles enrolled.
        """
        if not self._profiles:
            return None, 0.0

        embedding = self._embed(wav_path)
        if embedding is None:
            return None, 0.0

        best_name  = None
        best_score = 0.0
        for name, profile in self._profiles.items():
            # Cosine similarity
            score = float(np.dot(embedding, profile) /
                          (np.linalg.norm(embedding) * np.linalg.norm(profile)))
            if score > best_score:
                best_score = score
                best_name  = name

        if best_score >= CONFIDENCE_THRESHOLD:
            return best_name, round(best_score, 3)
        return None, round(best_score, 3)

    def identify_all(self, wav_path: str) -> list[tuple[str | None, float]]:
        """
        Detect ALL speakers present in a clip using sliding 2.5s windows.
        Returns a list of (name, confidence) for every enrolled speaker
        whose best-window score exceeds CONFIDENCE_THRESHOLD, sorted by
        confidence descending.  Falls back to identify() on any error.
        """
        if not self._profiles:
            return []
        import warnings, wave as _wave
        try:
            with _wave.open(wav_path, "rb") as wf:
                sr  = wf.getframerate()
                sw  = wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())

            dtype = np.int16 if sw == 2 else np.int32
            audio = np.frombuffer(raw, dtype=dtype).astype(np.float32)
            audio /= float(np.iinfo(dtype).max)

            TARGET_SR = 16_000
            if sr != TARGET_SR:
                n_new = int(len(audio) * TARGET_SR / sr)
                audio = np.interp(
                    np.linspace(0.0, 1.0, n_new),
                    np.linspace(0.0, 1.0, len(audio)),
                    audio,
                )

            from resemblyzer import preprocess_wav
            enc = self._get_encoder()

            win_samples  = int(2.5 * TARGET_SR)
            step_samples = int(1.5 * TARGET_SR)
            best: dict[str, float] = {}   # name → best cosine score

            pos = 0
            while pos < len(audio):
                seg = audio[pos : pos + win_samples]
                pos += step_samples
                if len(seg) < int(0.5 * TARGET_SR):
                    break
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    try:
                        proc = preprocess_wav(seg, source_sr=TARGET_SR)
                        emb  = enc.embed_utterance(proc)
                    except Exception:
                        continue
                for name, profile in self._profiles.items():
                    score = float(
                        np.dot(emb, profile)
                        / (np.linalg.norm(emb) * np.linalg.norm(profile) + 1e-9)
                    )
                    if score > best.get(name, 0.0):
                        best[name] = score

            result = [
                (n, round(s, 3))
                for n, s in best.items()
                if s >= CONFIDENCE_THRESHOLD
            ]
            result.sort(key=lambda x: -x[1])
            return result

        except Exception as e:
            self.last_error = str(e)
            # graceful fallback to single-speaker
            name, conf = self.identify(wav_path)
            return [(name, conf)] if name else []

    def is_available(self) -> bool:
        try:
            import resemblyzer  # noqa: F401
            return True
        except ImportError:
            return False
