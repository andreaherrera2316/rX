# core/speaker_id.py — resemblyzer speaker identification
from __future__ import annotations
import numpy as np
from pathlib import Path
from interfaces.speaker_id import ISpeakerID


class VoiceID(ISpeakerID):
    """Speaker identification via resemblyzer voice embeddings."""

    def __init__(self, profiles_dir: str | Path = "memory/voices",
                 threshold: float = 0.75):
        self.profiles_dir = Path(profiles_dir)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self.threshold  = threshold
        self._encoder   = None
        self._profiles: dict[str, np.ndarray] = {}
        self.last_error = ""
        self._load_profiles()

    def _get_encoder(self):
        if self._encoder is None:
            import warnings
            import os as _os
            _os.environ.setdefault("RESEMBLYZER_VERBOSITY", "0")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                from resemblyzer import VoiceEncoder
                self._encoder = VoiceEncoder()
            print("[speaker_id] encoder loaded")
        return self._encoder

    def _embed(self, wav_path: str) -> "np.ndarray | None":
        self.last_error = ""
        try:
            import warnings, wave as _wave
            from resemblyzer import preprocess_wav

            with _wave.open(wav_path, "rb") as wf:
                sr, n_ch, sw = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())

            dtype = np.int16 if sw == 2 else np.int32
            audio = np.frombuffer(raw, dtype=dtype).astype(np.float32)
            if n_ch > 1:
                audio = audio[::n_ch]
            audio /= float(np.iinfo(dtype).max)

            TARGET = 16_000
            if sr != TARGET:
                audio = np.interp(np.linspace(0, 1, int(len(audio) * TARGET / sr)),
                                  np.linspace(0, 1, len(audio)), audio)

            wav_proc = preprocess_wav(audio, source_sr=TARGET)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return self._get_encoder().embed_utterance(wav_proc)
        except Exception as e:
            self.last_error = str(e)
            return None

    def _load_profiles(self):
        self._profiles.clear()
        for f in self.profiles_dir.glob("*.npy"):
            self._profiles[f.stem] = np.load(f)
        if self._profiles:
            print(f"[speaker_id] {len(self._profiles)} profiles: "
                  f"{', '.join(sorted(self._profiles))}")

    def enroll(self, name: str, wav_path: str) -> bool:
        emb = self._embed(wav_path)
        if emb is None:
            return False
        if name in self._profiles:
            emb = (self._profiles[name] + emb) / 2
            emb /= np.linalg.norm(emb)
        np.save(self.profiles_dir / f"{name}.npy", emb)
        self._profiles[name] = emb
        return True

    def identify_all(self, wav_path: str) -> list[tuple[str | None, float]]:
        if not self._profiles:
            return []
        import warnings, wave as _wave
        try:
            with _wave.open(wav_path, "rb") as wf:
                sr, sw = wf.getframerate(), wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())
            dtype = np.int16 if sw == 2 else np.int32
            audio = np.frombuffer(raw, dtype=dtype).astype(np.float32)
            audio /= float(np.iinfo(dtype).max)
            TARGET = 16_000
            if sr != TARGET:
                audio = np.interp(np.linspace(0, 1, int(len(audio) * TARGET / sr)),
                                  np.linspace(0, 1, len(audio)), audio)
            from resemblyzer import preprocess_wav
            enc  = self._get_encoder()
            win  = int(2.5 * TARGET)
            step = int(1.5 * TARGET)
            best: dict[str, float] = {}
            pos  = 0
            while pos < len(audio):
                seg = audio[pos : pos + win]
                pos += step
                if len(seg) < int(0.5 * TARGET):
                    break
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    try:
                        emb = enc.embed_utterance(preprocess_wav(seg, source_sr=TARGET))
                    except Exception:
                        continue
                for name, profile in self._profiles.items():
                    s = float(np.dot(emb, profile) /
                              (np.linalg.norm(emb) * np.linalg.norm(profile) + 1e-9))
                    if s > best.get(name, 0.0):
                        best[name] = s
            result = [(n, round(s, 3)) for n, s in best.items() if s >= self.threshold]
            result.sort(key=lambda x: -x[1])
            return result
        except Exception as e:
            self.last_error = str(e)
            return []

    def is_available(self) -> bool:
        try:
            import resemblyzer  # noqa: F401
            return True
        except ImportError:
            return False
