#!/usr/bin/env python3
# monitor.py — mX voice interface
#
# Pipeline (VAD-driven, fully automatic):
#   [Pico mic] → serial reader → VAD thread → utterance WAV
#                                                  ↓ parallel
#                              Whisper STT ────────┤
#                              VoiceID identify_all ┘
#                                    ↓
#                          wake word / proactive dice
#                                    ↓
#                        KnowledgeBase context + Ollama LLM
#                              (streaming token-by-token)
#                                    ↓
#                     sentence accumulator → MacSpeaker TTS
#                         (each sentence spoken as it arrives)
#
# UI states:  LISTENING · CAPTURING · PROCESSING · SPEAKING · MUTED
#
# Controls:
#   space   mute / unmute
#   e       live-enroll a new voice (type name → VAD captures speech)
#   c       clear conversation history
#   q       quit

import sys, os, glob, time, math, wave, struct, threading, curses, collections
import queue, random, re
from concurrent.futures import ThreadPoolExecutor, as_completed

import serial, serial.tools.list_ports

from transcriber import get_transcriber
from agent       import get_agent, has_wake_word
from speaker     import get_speaker
from voice_id    import VoiceID
from knowledge   import KnowledgeBase

# ── Constants ────────────────────────────────────────────
SAMPLE_RATE  = 8_000
SILENCE      = 2048
FPS          = 30
NOISE_FLOOR  = 80

# ── VAD (Voice Activity Detection) ───────────────────────
VAD_SPEECH_VOL    = 8.0    # vol% that counts as speech
VAD_ONSET_COUNT   = 3      # consecutive 50ms ticks above threshold → onset (~150ms)
VAD_SILENCE_COUNT = 25     # consecutive 50ms ticks below threshold → end (~1.25s)
VAD_MIN_DURATION  = 0.8    # seconds — shorter clips discarded
VAD_MAX_DURATION  = 25.0   # seconds — hard cap
VAD_LOOKBACK_SEC  = 0.4    # seconds of pre-speech audio prepended

# ── Interrupt ─────────────────────────────────────────────
INTERRUPT_VOL     = 18.0   # vol% while Max is speaking → interrupt him

# ── Speaker caching ──────────────────────────────────────
SPEAKER_CACHE_TIMEOUT = 8.0  # seconds — reuse last speaker ID for follow-up turns

# ── Proactive response chances ────────────────────────────
PROACTIVE_KNOWN_CHANCE   = 0.30
PROACTIVE_UNKNOWN_CHANCE = 0.50

# ── Sentence splitter ─────────────────────────────────────
_SENT_RE = re.compile(r'(?<=[.!?])\s+')

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

# ── Color pairs ──────────────────────────────────────────
C_LOW    = 1   # green
C_MID    = 2   # yellow
C_HIGH   = 3   # red
C_CYAN   = 4   # cyan
C_REC    = 5   # red bold
C_LABEL  = 6   # yellow
C_DIM    = 7   # white
C_SEL    = 8   # black on green
C_AGENT  = 9   # magenta — agent waveform
C_YOU    = 10  # blue bold — "YOU" label
C_BUBBLE = 11  # cyan — agent speech bubble
C_MUTE   = 12  # red — muted state

# ── UI states ─────────────────────────────────────────────
STATE_LISTENING  = "LISTENING"
STATE_CAPTURING  = "CAPTURING"
STATE_PROCESSING = "PROCESSING"
STATE_SPEAKING   = "SPEAKING"
STATE_MUTED      = "MUTED"


# ══════════════════════════════════════════════════════════
class MicMonitor:

    def __init__(self, port: str):
        self.port   = port
        self.ser: serial.Serial | None = None
        self._lock  = threading.Lock()

        # ── Audio buffers ─────────────────────────────────
        self.user_samples: collections.deque[int] = collections.deque(maxlen=16_000)
        self.user_vol_pct = 0.0

        # agent_samples is owned by the Speaker instance (wired in connect())
        self.agent_samples: collections.deque[int] = collections.deque(maxlen=8_000)

        # ── State ─────────────────────────────────────────
        self.running   = True
        self.mic_alive = False
        self.muted     = False

        # UI state machine
        self._ui_state = STATE_LISTENING
        self.spinner_frame = 0

        # Conversation history [{role: str, text: str}]
        self.conversation: list[dict] = []

        # Backends (assigned in connect())
        self._agent    = None
        self._speaker  = None
        self._voice_id = VoiceID()
        self._kb       = KnowledgeBase()

        # Speaker caching
        self._last_speaker_name: str | None = None
        self._last_speaker_conf: float      = 0.0
        self._last_speaker_time: float      = 0.0

        # Currently identified speaker (for UI display)
        self.speaker_name: str | None = None
        self.speaker_conf: float      = 0.0

        # ── VAD state ─────────────────────────────────────
        self._vad_collecting = False
        self._vad_samples:  list[int] = []
        self._vad_lookback: collections.deque = collections.deque(
            maxlen=int(VAD_LOOKBACK_SEC * SAMPLE_RATE))
        self.vad_active = False

        # Pipeline queue: (entry_dict, addressed: bool|None)
        self._pipeline_queue: queue.Queue = queue.Queue(maxsize=10)

        # ── Enrollment state ──────────────────────────────
        # Phase: None | "name" | "capture"
        self._enroll_phase: str | None = None
        self._enroll_name  = ""
        self._enroll_path: str | None = None   # WAV saved during live capture

        # Recordings (for enrollment browser)
        self.recordings: list[dict] = []
        self.selected = 0
        self._load_existing_recordings()

    # ── Pre-load existing WAV files ───────────────────────
    def _load_existing_recordings(self):
        rec_dir = os.path.dirname(os.path.abspath(__file__))
        paths   = sorted(glob.glob(os.path.join(rec_dir, "rec_*.wav")) +
                         glob.glob(os.path.join(rec_dir, "enroll_*.wav")))
        for path in paths:
            txt_path = path.replace(".wav", ".txt")
            text = None
            if os.path.exists(txt_path):
                try:
                    with open(txt_path) as f:
                        text = f.read().strip() or None
                except Exception:
                    pass
            try:
                with wave.open(path, "rb") as wf:
                    duration = wf.getnframes() / wf.getframerate()
            except Exception:
                duration = 0.0
            self.recordings.append({
                "name": os.path.basename(path),
                "path": path,
                "duration": duration,
                "text": text,
            })
        if self.recordings:
            self.selected = len(self.recordings) - 1

    # ── Connect ──────────────────────────────────────────
    def connect(self) -> bool:
        self._agent   = get_agent()
        self._speaker = get_speaker()
        self.agent_samples = self._speaker.agent_samples

        try:
            self.ser = serial.Serial(self.port, 115200, timeout=2)
            time.sleep(1.0)
            self.ser.reset_input_buffer()
            self.ser.write(b"maquina de la chamba, yo te invoco\r")
            self.ser.flush()
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if b"MIC_READY" in self.ser.readline():
                    self.mic_alive = True
                    return True
            return False
        except serial.SerialException as e:
            return False

    # ── Reader thread ─────────────────────────────────────
    def _reader(self):
        buf = bytearray()
        while self.running:
            try:
                chunk = self.ser.read(64)
            except Exception:
                break
            if not chunk:
                continue
            buf.extend(chunk)
            if b"MIC_DONE" in buf:
                self.mic_alive = False
                self.running   = False
                break
            while len(buf) >= 2:
                if buf[1] > 0x0F:
                    buf = buf[2:]
                    continue
                sample = struct.unpack_from("<H", buf, 0)[0]
                buf    = buf[2:]
                with self._lock:
                    self.user_samples.append(sample)
                    self._vad_lookback.append(sample)
                    if self._vad_collecting:
                        self._vad_samples.append(sample)
            with self._lock:
                if len(self.user_samples) >= 64:
                    recent = list(self.user_samples)[-64:]
                    rms    = math.sqrt(sum((s - SILENCE)**2 for s in recent) / 64)
                    gated  = max(0.0, rms - NOISE_FLOOR)
                    self.user_vol_pct = min(100.0, gated / (SILENCE / 2) * 100)

    # ── Save buffer as WAV ────────────────────────────────
    def _save_wav(self, buf: list[int], filename: str) -> str:
        path = os.path.join(os.path.dirname(__file__), filename)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            for s in buf:
                signed = max(-32768, min(32767, int((s - SILENCE) / SILENCE * 32767)))
                wf.writeframes(struct.pack("<h", signed))
        return path

    # ── VAD: save clip + queue for pipeline ──────────────
    def _vad_save_queue(self, buf: list[int]):
        filename = f"rec_{int(time.time())}.wav"
        path     = self._save_wav(buf, filename)
        duration = len(buf) / SAMPLE_RATE
        entry = {"name": filename, "path": path, "duration": duration, "text": None}
        with self._lock:
            self.recordings.append(entry)
            self.selected = len(self.recordings) - 1
        try:
            self._pipeline_queue.put_nowait((entry, None))
        except queue.Full:
            pass

    # ── VAD: save enrollment clip ─────────────────────────
    def _vad_save_enroll(self, buf: list[int]) -> str:
        name     = self._enroll_name or "unknown"
        filename = f"enroll_{name}_{int(time.time())}.wav"
        path     = self._save_wav(buf, filename)
        return path

    # ── VAD thread ───────────────────────────────────────
    def _vad_thread(self):
        """
        50ms tick. Idle → onset → speaking → end.
        Routes end-of-utterance to either the enrollment capture
        or the normal pipeline queue.
        Also detects loud speech while Max is talking → interrupt.
        """
        state       = "idle"
        loud_count  = 0
        quiet_count = 0

        while self.running:
            time.sleep(0.05)

            # ── Interrupt detection ───────────────────────
            if self._speaker and self._speaker.is_speaking():
                if self.user_vol_pct >= INTERRUPT_VOL:
                    self._speaker.interrupt()
                    # Drop current VAD state cleanly
                    with self._lock:
                        self._vad_collecting = False
                        self._vad_samples.clear()
                    state = "idle"
                    loud_count = quiet_count = 0
                    self.vad_active = False
                # Don't start new captures while still speaking (echo)
                continue

            # ── Mute: no captures ─────────────────────────
            if self.muted:
                if state == "speaking":
                    with self._lock:
                        self._vad_collecting = False
                        self._vad_samples.clear()
                    state = "idle"
                    loud_count = quiet_count = 0
                    self.vad_active = False
                continue

            vol  = self.user_vol_pct
            loud = vol >= VAD_SPEECH_VOL

            if state == "idle":
                if loud:
                    loud_count += 1
                    if loud_count >= VAD_ONSET_COUNT:
                        state = "speaking"
                        quiet_count = 0
                        with self._lock:
                            self._vad_samples    = list(self._vad_lookback)
                            self._vad_collecting = True
                        self.vad_active = True
                else:
                    loud_count = 0

            elif state == "speaking":
                if loud:
                    quiet_count = 0
                else:
                    quiet_count += 1

                with self._lock:
                    dur = len(self._vad_samples) / SAMPLE_RATE

                end = (quiet_count >= VAD_SILENCE_COUNT) or (dur >= VAD_MAX_DURATION)
                if end:
                    state      = "idle"
                    loud_count = quiet_count = 0
                    self.vad_active = False
                    with self._lock:
                        self._vad_collecting = False
                        buf = self._vad_samples[:]
                        self._vad_samples.clear()

                    if len(buf) / SAMPLE_RATE < VAD_MIN_DURATION:
                        continue

                    # ── Enrollment capture ────────────────
                    if self._enroll_phase == "capture":
                        path = self._vad_save_enroll(buf)
                        self._enroll_path  = path
                        self._enroll_phase = "done"
                    else:
                        self._vad_save_queue(buf)

    # ── Pipeline loop ─────────────────────────────────────
    def _pipeline_loop(self):
        while self.running:
            try:
                entry, addressed = self._pipeline_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self._process_utterance(entry, addressed)

    # ── Pipeline: STT + ID (parallel) → LLM stream → TTS ─
    def _process_utterance(self, entry: dict, addressed: bool | None):
        self._ui_state = STATE_PROCESSING

        # ── Stage 1: STT + Speaker ID in parallel ────────
        stt = get_transcriber()
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_stt = pool.submit(stt.transcribe, entry["path"])
            f_vid = pool.submit(self._voice_id.identify_all, entry["path"])

            text      = ""
            lang      = "en"
            speakers  = []
            for fut in as_completed([f_stt, f_vid]):
                if fut == f_stt:
                    try:
                        text = fut.result() or ""
                        lang = getattr(stt, "last_language", "en")
                    except Exception:
                        text, lang = "", "en"
                else:
                    try:
                        speakers = fut.result()
                    except Exception:
                        speakers = []

        entry["text"] = text or "(no speech)"
        txt_path = entry["path"].replace(".wav", ".txt")
        try:
            with open(txt_path, "w") as f:
                f.write(entry["text"] + "\n")
        except Exception:
            pass

        if not text.strip():
            self._ui_state = STATE_LISTENING
            return

        # ── Speaker caching ───────────────────────────────
        now = time.monotonic()
        if (self._last_speaker_name and
                now - self._last_speaker_time < SPEAKER_CACHE_TIMEOUT):
            # Reuse cached speaker for fast follow-up turns
            known     = [(self._last_speaker_name, self._last_speaker_conf)]
            all_names = [self._last_speaker_name]
        else:
            known     = [(n, c) for n, c in speakers if n]
            all_names = [n for n, c in known]
            if known:
                self._last_speaker_name = known[0][0]
                self._last_speaker_conf = known[0][1]
                self._last_speaker_time = now

        self.speaker_name = known[0][0] if known else None
        self.speaker_conf = known[0][1] if known else 0.0
        display_name      = self.speaker_name or "unknown"

        self.conversation.append({"role": display_name, "text": text})

        # ── KB context ────────────────────────────────────
        self._kb.reload()
        context = self._kb.context_for(self.speaker_name)
        if len(all_names) > 1:
            context += f"\n\nOther detected speakers: {', '.join(all_names[1:])}"
        self._agent.set_context(context)

        # ── Should Max respond? ───────────────────────────
        if addressed is None:
            addressed = has_wake_word(text)

        if addressed:
            should_respond = True
            prompt = text
        else:
            dice = random.random()
            if all_names:
                should_respond = dice < PROACTIVE_KNOWN_CHANCE
                names_str = " and ".join(all_names)
                prompt = (
                    f'[You overheard {names_str} saying: "{text}". '
                    f'They were not talking to you. React briefly in character — '
                    f'greet them, make a remark, or tease them. One sentence max.]'
                )
            else:
                should_respond = dice < PROACTIVE_UNKNOWN_CHANCE
                prompt = (
                    f'[An unknown voice said: "{text}". '
                    f'React — ask who they are, be curious or playful. One sentence max.]'
                )

        if not should_respond:
            self._ui_state = STATE_LISTENING
            return

        # ── Stage 2: LLM stream → sentence-by-sentence TTS ─
        self._ui_state = STATE_SPEAKING
        full_reply  = ""
        sentence_buf = ""

        try:
            for token in self._agent.chat_stream(prompt):
                # Check if we were interrupted mid-stream
                if self._speaker and self._speaker.was_interrupted:
                    break

                full_reply   += token
                sentence_buf += token

                # Flush on sentence boundary
                sentences = _SENT_RE.split(sentence_buf)
                if len(sentences) > 1:
                    for s in sentences[:-1]:
                        s = s.strip()
                        if s:
                            self._ui_state = STATE_SPEAKING
                            self._speaker.speak(s, lang=lang)
                            if self._speaker.was_interrupted:
                                break
                    sentence_buf = sentences[-1]
                    if self._speaker.was_interrupted:
                        break

            # Speak any remaining fragment
            if sentence_buf.strip() and not (
                    self._speaker and self._speaker.was_interrupted):
                self._speaker.speak(sentence_buf.strip(), lang=lang)

        except Exception as e:
            full_reply = f"(agent error: {e})"
            try:
                self._speaker.speak(full_reply, lang=lang)
            except Exception:
                pass

        if full_reply:
            self.conversation.append({"role": "mX", "text": full_reply})

        self._ui_state = STATE_MUTED if self.muted else STATE_LISTENING

    # ── Enrollment: run pipeline for enroll WAV ──────────
    def _enroll_finalize(self, name: str, path: str):
        """Enroll the captured WAV and have Max confirm."""
        ok = self._voice_id.enroll(name, path)
        if ok:
            if not self._kb.get_person(name):
                self._kb.set_person(name)
            msg = f"Got it, enrolled {name}. Hey {name}, welcome to the machine."
        else:
            err = self._voice_id.last_error
            msg = f"Enrollment failed. {err[:60]}" if err else "Enrollment failed, sorry."
        lang = getattr(get_transcriber(), "last_language", "en")
        self.conversation.append({"role": "mX", "text": msg})
        if self._speaker:
            self._ui_state = STATE_SPEAKING
            self._speaker.speak(msg, lang="en")   # always English for system msgs
        self._ui_state = STATE_MUTED if self.muted else STATE_LISTENING

    def stop_stream(self):
        if self.ser and self.mic_alive:
            try:
                self.ser.write(b"s")
                self.ser.flush()
            except Exception:
                pass

    def clear_conversation(self):
        self.conversation.clear()
        if self._agent:
            self._agent.reset()
        self._last_speaker_name = None
        self._last_speaker_time = 0.0

    # ── Draw helpers ─────────────────────────────────────
    def _draw_wave(self, stdscr, samples: collections.deque, top: int,
                   height: int, width: int, color_low: int, color_hi: int):
        if height < 2:
            return
        mid = top + height // 2
        for col in range(width):
            try:
                stdscr.addch(mid, col, "·", curses.color_pair(C_DIM))
            except curses.error:
                pass

        snap = list(samples)[-width:] if samples else []
        if not snap:
            return
        if len(snap) > width:
            step = len(snap) / width
            snap = [snap[int(i * step)] for i in range(width)]

        half = height // 2 - 1
        for col_i, s in enumerate(snap):
            col = col_i + max(0, width - len(snap))
            if col >= width:
                break
            if abs(s - SILENCE) < NOISE_FLOOR:
                dev, amplitude = 0.0, 0.0
            else:
                dev       = (s - SILENCE) / SILENCE
                amplitude = abs(dev)
            offset = int(-dev * half)
            row    = max(top, min(top + height - 1, mid + offset))
            pair   = color_low if amplitude < 0.45 else color_hi
            attr   = curses.color_pair(pair) | curses.A_BOLD
            r0, r1 = (row, mid) if row <= mid else (mid, row)
            for r in range(r0, r1 + 1):
                try:
                    ch = "┼" if r == mid else ("▓" if r in (r0, r1) else "█")
                    stdscr.addch(r, col, ch, attr)
                except curses.error:
                    pass

    def _draw_vol_bar(self, stdscr, row: int, width: int,
                      vol: float, label: str, is_active: bool, color: int):
        bw     = max(1, width - len(label) - 10)
        filled = int(bw * vol / 100)
        try:
            stdscr.addstr(row, 0, label, curses.color_pair(color) | curses.A_BOLD)
        except curses.error:
            pass
        x = len(label)
        for i in range(bw):
            pair = C_LOW if i/bw < 0.5 else (C_MID if i/bw < 0.8 else C_HIGH)
            if color == C_AGENT:
                pair = C_AGENT
            ch = "█" if i < filled else "░"
            try:
                stdscr.addch(row, x + i, ch, curses.color_pair(pair))
            except curses.error:
                pass
        tag = f" {int(vol):3d}%"
        if is_active:
            tag += "  ●"
        try:
            stdscr.addstr(row, x + bw, tag, curses.color_pair(color) | curses.A_BOLD)
        except curses.error:
            pass

    def _draw_state_badge(self, stdscr, row: int, width: int):
        """Right-aligned state badge in the title bar."""
        state = self._ui_state
        if self.muted:
            state = STATE_MUTED

        icons = {
            STATE_LISTENING:  ("○ LISTENING",  C_LOW),
            STATE_CAPTURING:  ("● CAPTURING",  C_MID),
            STATE_PROCESSING: (f"{SPINNER[self.spinner_frame % len(SPINNER)]} PROCESSING", C_CYAN),
            STATE_SPEAKING:   ("♪ SPEAKING",   C_AGENT),
            STATE_MUTED:      ("✕ MUTED",      C_MUTE),
        }
        text, color = icons.get(state, ("○ LISTENING", C_LOW))
        badge = f" {text} "
        try:
            stdscr.addstr(row, max(0, width - 1 - len(badge)), badge[:width - 1],
                          curses.color_pair(color) | curses.A_BOLD | curses.A_REVERSE)
        except curses.error:
            pass

    def _draw_conversation(self, stdscr, top: int, height: int, width: int):
        if height < 1:
            return
        lines = []
        for msg in self.conversation:
            who      = msg["role"]
            text     = msg["text"]
            is_agent = (who == "mX")
            label    = "mX" if is_agent else who
            prefix   = f"  {label} › "
            col      = C_BUBBLE if is_agent else C_YOU
            avail    = width - len(prefix) - 1
            words, line = text.split(), []
            for w in words:
                if sum(len(x)+1 for x in line) + len(w) > avail:
                    lines.append((col, prefix + " ".join(line)))
                    prefix = " " * len(prefix)
                    line   = [w]
                else:
                    line.append(w)
            if line:
                lines.append((col, prefix + " ".join(line)))

        visible = lines[-height:] if len(lines) > height else lines
        for i, (col, text) in enumerate(visible):
            try:
                stdscr.addstr(top + i, 0, text[:width - 1], curses.color_pair(col))
            except curses.error:
                pass

    def _draw_enroll_overlay(self, stdscr, h: int, w: int):
        """Enrollment modal — two phases: 'name' input, then 'capture' pulsing."""
        box_w = min(62, w - 4)
        box_h = 8
        bx    = max(0, (w - box_w) // 2)
        by    = max(0, (h - box_h) // 2)

        for r in range(by, by + box_h):
            try:
                stdscr.addstr(r, bx, " " * box_w, curses.color_pair(C_SEL))
            except curses.error:
                pass

        tb = "╔" + "═" * (box_w - 2) + "╗"
        bb = "╚" + "═" * (box_w - 2) + "╝"
        mb = "║" + " " * (box_w - 2) + "║"
        sb = "╠" + "═" * (box_w - 2) + "╣"
        try:
            stdscr.addstr(by,         bx, tb[:w - bx - 1], curses.color_pair(C_LABEL) | curses.A_BOLD)
            stdscr.addstr(by + box_h - 1, bx, bb[:w - bx - 1], curses.color_pair(C_LABEL) | curses.A_BOLD)
            for r in range(by + 1, by + box_h - 1):
                stdscr.addstr(r, bx, mb[:w - bx - 1], curses.color_pair(C_LABEL) | curses.A_BOLD)
            stdscr.addstr(by + box_h - 3, bx, sb[:w - bx - 1], curses.color_pair(C_LABEL) | curses.A_BOLD)
        except curses.error:
            pass

        title = "  Enroll Voice  "
        try:
            stdscr.addstr(by + 1, bx + (box_w - len(title)) // 2, title,
                          curses.color_pair(C_LABEL) | curses.A_BOLD | curses.A_REVERSE)
        except curses.error:
            pass

        if self._enroll_phase == "name":
            field_w = box_w - 14
            cursor  = "█" if int(time.time() * 2) % 2 == 0 else " "
            field   = (self._enroll_name + cursor)[:field_w].ljust(field_w)
            try:
                stdscr.addstr(by + 3, bx + 2, " Name: ",
                              curses.color_pair(C_CYAN) | curses.A_BOLD)
                stdscr.addstr(by + 3, bx + 9, field[:box_w - 11],
                              curses.color_pair(C_LOW) | curses.A_BOLD)
                stdscr.addstr(by + 4, bx + 2, " Speak a few seconds after pressing Enter",
                              curses.color_pair(C_DIM))
                stdscr.addstr(by + box_h - 2, bx + 2,
                              " Enter → start capture   Esc → cancel",
                              curses.color_pair(C_DIM))
            except curses.error:
                pass

        elif self._enroll_phase == "capture":
            pulse = SPINNER[self.spinner_frame % len(SPINNER)]
            name  = self._enroll_name or "?"
            try:
                msg = f" {pulse}  Listening for {name}...  speak now!"
                stdscr.addstr(by + 3, bx + 2, msg[:box_w - 4],
                              curses.color_pair(C_MID) | curses.A_BOLD)
                stdscr.addstr(by + box_h - 2, bx + 2,
                              " Esc → cancel",
                              curses.color_pair(C_DIM))
            except curses.error:
                pass

        elif self._enroll_phase == "done":
            try:
                stdscr.addstr(by + 3, bx + 2, " Enrolling... please wait",
                              curses.color_pair(C_CYAN) | curses.A_BOLD)
            except curses.error:
                pass

    # ── Main UI loop ─────────────────────────────────────
    def run_ui(self, stdscr):
        curses.curs_set(0)
        stdscr.nodelay(True)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(C_LOW,    curses.COLOR_GREEN,   -1)
        curses.init_pair(C_MID,    curses.COLOR_YELLOW,  -1)
        curses.init_pair(C_HIGH,   curses.COLOR_RED,     -1)
        curses.init_pair(C_CYAN,   curses.COLOR_CYAN,    -1)
        curses.init_pair(C_REC,    curses.COLOR_RED,     -1)
        curses.init_pair(C_LABEL,  curses.COLOR_YELLOW,  -1)
        curses.init_pair(C_DIM,    curses.COLOR_WHITE,   -1)
        curses.init_pair(C_SEL,    curses.COLOR_BLACK,   curses.COLOR_GREEN)
        curses.init_pair(C_AGENT,  curses.COLOR_MAGENTA, -1)
        curses.init_pair(C_YOU,    curses.COLOR_BLUE,    -1)
        curses.init_pair(C_BUBBLE, curses.COLOR_CYAN,    -1)
        curses.init_pair(C_MUTE,   curses.COLOR_RED,     -1)

        agent_vol = 0.0

        while self.running:
            # Update state badge from external flags
            if self.muted:
                self._ui_state = STATE_MUTED
            elif self.vad_active and self._ui_state == STATE_LISTENING:
                self._ui_state = STATE_CAPTURING

            h, w = stdscr.getmaxyx()
            stdscr.erase()

            # ── Layout ────────────────────────────────────
            avail   = max(0, h - 7)
            user_h  = max(3, int(avail * 0.40))
            agent_h = max(2, int(avail * 0.25))
            convo_h = max(1, avail - user_h - agent_h)

            ROW_TITLE  = 0
            ROW_UVOL   = 1
            ROW_DIV1   = 2
            ROW_UWAVE  = 3
            ROW_DIV2   = ROW_UWAVE  + user_h
            ROW_AVOL   = ROW_DIV2   + 1
            ROW_AWAVE  = ROW_AVOL   + 1
            ROW_DIV3   = ROW_AWAVE  + agent_h
            ROW_CONVO  = ROW_DIV3   + 1
            ROW_STATUS = h - 1

            # ── Title ─────────────────────────────────────
            title = f" Max (mX)  ·  {self.port}  ·  {SAMPLE_RATE} Hz  ·  llama3.2 "
            try:
                stdscr.addstr(ROW_TITLE, 0, title[:w - 1].ljust(w - 1),
                              curses.color_pair(C_LABEL) | curses.A_BOLD | curses.A_REVERSE)
            except curses.error:
                pass
            self._draw_state_badge(stdscr, ROW_TITLE, w)

            # ── User vol bar ──────────────────────────────
            who      = self.speaker_name or "?"
            conf_tag = f" ({int(self.speaker_conf * 100)}%)" if self.speaker_name else ""
            label    = f" {who}{conf_tag}  "
            self._draw_vol_bar(stdscr, ROW_UVOL, w,
                               self.user_vol_pct, label, self.vad_active, C_YOU)

            # ── Dividers ──────────────────────────────────
            div = "─" * (w - 1)
            for dr in (ROW_DIV1, ROW_DIV2, ROW_DIV3):
                try:
                    stdscr.addstr(dr, 0, div, curses.color_pair(C_LABEL))
                except curses.error:
                    pass

            # ── User waveform ─────────────────────────────
            with self._lock:
                user_snap = self.user_samples
            self._draw_wave(stdscr, user_snap, ROW_UWAVE, user_h, w - 1, C_LOW, C_MID)

            # ── Agent vol bar ─────────────────────────────
            is_speaking = self._speaker.is_speaking() if self._speaker else False
            if is_speaking and self.agent_samples:
                recent    = list(self.agent_samples)[-64:]
                rms       = math.sqrt(sum((s - SILENCE)**2 for s in recent) / len(recent))
                agent_vol = min(100.0, rms / (SILENCE / 2) * 100)
            else:
                agent_vol *= 0.85
            self._draw_vol_bar(stdscr, ROW_AVOL, w,
                               agent_vol, "  mX  ", is_speaking, C_AGENT)

            # ── Agent waveform ────────────────────────────
            self._draw_wave(stdscr, self.agent_samples,
                            ROW_AWAVE, agent_h, w - 1, C_AGENT, C_HIGH)

            # ── Conversation ──────────────────────────────
            convo_rows = max(1, ROW_STATUS - ROW_CONVO)
            self._draw_conversation(stdscr, ROW_CONVO, convo_rows, w)

            # ── Status bar ────────────────────────────────
            ctrl = " [space] mute  [e] enroll  [c] clear  [q] quit"
            try:
                stdscr.addstr(ROW_STATUS, 0, ctrl[:w - 1], curses.color_pair(C_DIM))
            except curses.error:
                pass

            # ── Enrollment overlay ─────────────────────────
            if self._enroll_phase is not None:
                self._draw_enroll_overlay(stdscr, h, w)

            stdscr.refresh()
            self.spinner_frame += 1

            # ── Keys ──────────────────────────────────────
            key = stdscr.getch()

            # Enrollment intercepts keys
            if self._enroll_phase == "name":
                if key in (10, 13):
                    name = self._enroll_name.strip()
                    if name:
                        self._enroll_phase = "capture"
                        # Announce we're listening
                        threading.Thread(
                            target=self._speaker.speak,
                            args=(f"Go ahead {name}, say a few sentences.", "en"),
                            daemon=True,
                        ).start()
                elif key == 27:
                    self._enroll_phase = None
                    self._enroll_name  = ""
                elif key in (curses.KEY_BACKSPACE, 127):
                    self._enroll_name = self._enroll_name[:-1]
                elif 32 <= key <= 126:
                    self._enroll_name += chr(key)

            elif self._enroll_phase == "capture":
                if key == 27:
                    self._enroll_phase = None
                    self._enroll_name  = ""
                # VAD thread writes to self._enroll_path and sets phase="done"

            elif self._enroll_phase == "done":
                # VAD just finished — finalize in background thread
                name = self._enroll_name
                path = self._enroll_path
                self._enroll_phase = None
                self._enroll_name  = ""
                self._enroll_path  = None
                threading.Thread(
                    target=self._enroll_finalize,
                    args=(name, path),
                    daemon=True,
                ).start()

            else:
                if key in (ord("q"), 3):
                    self.running = False
                elif key == ord(" "):
                    self.muted = not self.muted
                    if self.muted:
                        self._ui_state = STATE_MUTED
                        if self._speaker and self._speaker.is_speaking():
                            self._speaker.interrupt()
                    else:
                        self._ui_state = STATE_LISTENING
                elif key == ord("e"):
                    self._enroll_phase = "name"
                    self._enroll_name  = ""
                elif key == ord("c"):
                    self.clear_conversation()

            time.sleep(1 / FPS)

        self.stop_stream()


# ── Port detection ───────────────────────────────────────
def find_port() -> str | None:
    for p in serial.tools.list_ports.comports():
        if "2e8a" in (p.hwid or "").lower():
            return p.device
    matches = sorted(glob.glob("/dev/tty.usbmodem*") + glob.glob("/dev/cu.usbmodem*"))
    return matches[0] if matches else None


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else find_port()
    if not port:
        print("Pico not found. Usage: python3 monitor.py /dev/tty.usbmodem0011")
        sys.exit(1)

    print(f"Pico at {port} — invoking the machine...")
    mon = MicMonitor(port)
    if not mon.connect():
        print(f"Failed to connect: {mon.status if hasattr(mon, 'status') else 'serial error'}")
        sys.exit(1)

    threading.Thread(target=mon._reader,        daemon=True).start()
    threading.Thread(target=mon._vad_thread,    daemon=True).start()
    threading.Thread(target=mon._pipeline_loop, daemon=True).start()

    try:
        curses.wrapper(mon.run_ui)
    except KeyboardInterrupt:
        pass
    finally:
        mon.running = False
        mon.stop_stream()
        if mon.ser:
            mon.ser.close()

    for msg in mon.conversation:
        print(f"  {msg['role']:>8} › {msg['text']}")
    print("Done.")


if __name__ == "__main__":
    main()
