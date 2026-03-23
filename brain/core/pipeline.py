# core/pipeline.py — Audio processing pipeline
#
# Receives raw PCM chunks, drives VAD, runs STT ‖ SpeakerID in parallel,
# then LLM → sentence-by-sentence TTS. Emits events at every stage.
#
# All dependencies are injected as interfaces — no concrete imports.
# This is the piece that tests exercise most heavily.

from __future__ import annotations

import math
import os
import queue
import random
import re
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from interfaces.event_bus   import (IEventBus, VADOnset, Transcription,
                                    StateChange, AudioLevel,
                                    ReplyStarted, ReplyToken, ReplyComplete,
                                    TTSSpeaking, TTSDone, TTSInterrupted)
from interfaces.llm         import ILLM
from interfaces.tts         import ITTS
from interfaces.memory      import IMemory
from interfaces.transcriber import ITranscriber
from interfaces.speaker_id  import ISpeakerID
from interfaces.gate        import IGate, Identity
from core.vad               import VAD
from core.wake_word          import has_wake_word

_SENT_RE = re.compile(r'(?<=[.!?])\s+')

# ── Audio conversion ──────────────────────────────────────────────────────────

def _to_16bit(data: bytes) -> list[int]:
    """8-bit unsigned PCM → 16-bit signed."""
    return [(b - 128) << 8 for b in data]

def _pass_16bit(data: bytes) -> list[int]:
    n = len(data) // 2
    return list(struct.unpack_from(f"<{n}h", data)) if n else []

def _vol_pct(samples: list[int]) -> float:
    if not samples:
        return 0.0
    rms   = math.sqrt(sum(s * s for s in samples) / len(samples))
    gated = max(0.0, rms - 512)
    return min(100.0, gated / 16_383 * 100)


# ── Pipeline ─────────────────────────────────────────────────────────────────

class Pipeline:
    """
    Processes audio from any number of peripherals concurrently.
    One VAD per peripheral — utterances share the single pipeline queue.
    """

    def __init__(
        self,
        llm:          ILLM,
        tts:          ITTS,
        memory:       IMemory,
        events:       IEventBus,
        transcriber:  ITranscriber,
        speaker_id:   ISpeakerID,
        config:       dict,
        gate:         IGate | None = None,
    ):
        self._llm         = llm
        self._tts         = tts
        self._memory      = memory
        self._events      = events
        self._transcriber = transcriber
        self._speaker_id  = speaker_id
        self._gate        = gate

        cfg = config
        self._vad_cfg         = cfg.get("vad", {})
        self._recordings_dir  = cfg.get("memory", {}).get("recordings_dir",
                                                           "memory/recordings")
        self._interrupt_vol   = float(cfg.get("interrupt_vol_pct", 18.0))
        self._proactive_known = float(cfg.get("proactive", {}).get("known_chance",   0.30))
        self._proactive_unk   = float(cfg.get("proactive", {}).get("unknown_chance", 0.50))
        self._cache_timeout   = float(cfg.get("speaker_cache_timeout_s", 8.0))

        self._vads:      dict[str, VAD] = {}
        self._vads_lock  = threading.Lock()
        self._spk_cache: dict[str, tuple[str, float, float]] = {}

        self._queue = queue.Queue(maxsize=10)
        threading.Thread(target=self._loop, daemon=True).start()

    # ── Public: called by Brain ───────────────────────────────────────────────

    def process_text(self, text: str, lang: str, pid: str) -> None:
        """Process typed text input — bypasses VAD/STT, goes straight to LLM."""
        if not text.strip():
            return
        if self._gate:
            ident = Identity(name=None, role="anonymous", source="unknown", pid=pid)
            if not self._gate.check("text.chat", ident).allowed:
                return
        self._events.emit(Transcription(
            pid=pid, text=text, lang=lang, speaker=None, confidence=0.0))
        self._memory.log_message(role="unknown", text=text, lang=lang)
        context = self._memory.context_for(None)
        self._llm.set_context(context)
        self._respond(text, lang)

    def on_audio_chunk(self, pid: str, data: bytes, fmt: str) -> None:
        if fmt == "pcm_8bit_8khz":
            samples = _to_16bit(data)
        elif fmt in ("pcm_16bit_8khz", "pcm_16bit_16khz"):
            samples = _pass_16bit(data)
        else:
            return

        vol = _vol_pct(samples)
        self._events.emit(AudioLevel(pid=pid, vol_pct=vol))

        # Interrupt if user speaks while Max is talking
        if self._tts.is_speaking():
            if vol >= self._interrupt_vol:
                self._tts.interrupt()
                self._events.emit(TTSInterrupted())
                self._reset_vad(pid)
            return   # don't capture while Max is speaking (echo)

        sample_rate = 16_000 if fmt == "pcm_16bit_16khz" else 8_000

        with self._vads_lock:
            if pid not in self._vads:
                self._vads[pid] = VAD(
                    vad_cfg        = self._vad_cfg,
                    recordings_dir = self._recordings_dir,
                    on_utterance   = lambda path, dur, _pid=pid:
                        self._on_utterance(path, dur, _pid),
                    sample_rate    = sample_rate,
                )
                print(f"[pipeline] VAD created for {pid} @ {sample_rate}Hz")
            vad = self._vads[pid]

        was_active = vad.active
        vad.push_samples(samples)

        # Emit onset only on the rising edge (idle → active)
        if vad.active and not was_active:
            self._events.emit(VADOnset(pid=pid))
            self._events.emit(StateChange(state="CAPTURING"))

    def remove_ear(self, pid: str) -> None:
        with self._vads_lock:
            vad = self._vads.pop(pid, None)
        if vad:
            vad.stop()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _reset_vad(self, pid: str) -> None:
        with self._vads_lock:
            vad = self._vads.get(pid)
        if vad:
            with vad._lock:
                vad._collecting = False
                vad._samples.clear()
            vad.active = False

    def _on_utterance(self, wav_path: str, duration: float, pid: str) -> None:
        try:
            self._queue.put_nowait((wav_path, duration, pid))
            self._events.emit(StateChange(state="PROCESSING"))
        except queue.Full:
            print(f"[pipeline] queue full — dropped utterance from {pid}")

    def _loop(self) -> None:
        while True:
            try:
                wav_path, duration, pid = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self._process(wav_path, duration, pid)
            except Exception as e:
                print(f"[pipeline] error: {e}")
            finally:
                self._events.emit(StateChange(state="LISTENING"))

    def _process(self, wav_path: str, duration: float, pid: str) -> None:
        print(f"[pipeline] {os.path.basename(wav_path)} ({duration:.1f}s) from {pid}")

        # STT + SpeakerID in parallel
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_stt = pool.submit(self._transcriber.transcribe, wav_path)
            f_vid = pool.submit(self._speaker_id.identify_all, wav_path)
            text, lang, speakers = "", "en", []
            for fut in as_completed([f_stt, f_vid]):
                if fut is f_stt:
                    try:
                        text, lang = fut.result()
                        text = text or ""
                    except Exception:
                        text, lang = "", "en"
                else:
                    try:
                        speakers = fut.result()
                    except Exception:
                        speakers = []

        if not text.strip():
            return

        # Speaker cache
        now    = time.monotonic()
        cached = self._spk_cache.get(pid)
        if cached and (now - cached[2]) < self._cache_timeout:
            known     = [(cached[0], cached[1])]
            all_names = [cached[0]]
        else:
            known     = [(n, c) for n, c in speakers if n]
            all_names = [n for n, c in known]
            if known:
                self._spk_cache[pid] = (known[0][0], known[0][1], now)

        speaker_name = known[0][0] if known else None
        speaker_conf = known[0][1] if known else 0.0
        display_name = speaker_name or "unknown"

        self._events.emit(Transcription(
            pid=pid, text=text, lang=lang,
            speaker=speaker_name, confidence=speaker_conf,
        ))

        self._memory.log_message(role=display_name, text=text, lang=lang,
                                 speaker_name=speaker_name)

        context = self._memory.context_for(speaker_name)
        if len(all_names) > 1:
            context += f"\n\nOther detected speakers: {', '.join(all_names[1:])}"
        self._llm.set_context(context)

        # Should Max respond?
        addressed = has_wake_word(text)
        if addressed:
            should_respond, prompt = True, text
        else:
            dice = random.random()
            if all_names:
                should_respond = dice < self._proactive_known
                names_str = " and ".join(all_names)
                prompt = (f'[You overheard {names_str} saying: "{text}". '
                          f'React briefly. One sentence max.]')
            else:
                should_respond = dice < self._proactive_unk
                prompt = (f'[An unknown voice said: "{text}". '
                          f'Ask who they are. One sentence max.]')

        if not should_respond:
            return

        # Gate check — does this speaker have permission to trigger a response?
        if self._gate:
            ident = Identity(name=speaker_name, role="anonymous",
                             source="voice", pid=pid)
            if not self._gate.check("voice.respond", ident).allowed:
                return

        self._respond(prompt, lang)

    def _respond(self, prompt: str, lang: str) -> None:
        """LLM → sentence-by-sentence TTS. Used by both _process and process_text."""
        self._events.emit(StateChange(state="SPEAKING"))
        self._events.emit(ReplyStarted())
        full_reply = ""
        sentence_buf = ""

        try:
            for token in self._llm.chat_stream(prompt):
                if self._tts.was_interrupted:
                    break
                full_reply   += token
                sentence_buf += token
                self._events.emit(ReplyToken(token=token))
                sentences = _SENT_RE.split(sentence_buf)
                if len(sentences) > 1:
                    for s in sentences[:-1]:
                        s = s.strip()
                        if s:
                            self._events.emit(TTSSpeaking(text=s))
                            self._tts.speak(s, lang=lang)
                            if self._tts.was_interrupted:
                                self._events.emit(TTSInterrupted())
                                break
                    sentence_buf = sentences[-1]
                    if self._tts.was_interrupted:
                        break

            if sentence_buf.strip() and not self._tts.was_interrupted:
                self._events.emit(TTSSpeaking(text=sentence_buf.strip()))
                self._tts.speak(sentence_buf.strip(), lang=lang)

        except Exception as e:
            full_reply = f"(error: {e})"
            self._tts.speak(full_reply)

        self._events.emit(TTSDone())
        if full_reply:
            self._events.emit(ReplyComplete(text=full_reply, lang=lang))
            print(f"[pipeline] [Max] {full_reply!r}")
            self._memory.log_message(role="max", text=full_reply, lang=lang)
