#!/usr/bin/env python3
# monitor.py — mX voice interface
#
# Pipeline:
#   [Pico mic] → serial reader → user waveform
#                                     ↓ (on [t])
#                              Whisper STT → text + language
#                                               ↓
#                              VoiceID → speaker name
#                                               ↓
#                        KnowledgeBase → context for agent
#                                               ↓
#                                       Ollama LLM → response
#                                                        ↓
#                                       MacSpeaker TTS (lang-matched voice)
#
# Controls:
#   r       start recording
#   s       stop + save
#   t       transcribe → identify → ask mX → speak response
#   e       enroll selected recording as a known voice (type name then Enter)
#   j / k   navigate recording list (↑ ↓ also work)
#   c       clear conversation history
#   q       quit

import sys, os, glob, time, math, wave, struct, threading, curses, collections
import serial, serial.tools.list_ports

from transcriber import get_transcriber
from agent       import get_agent
from speaker     import get_speaker
from voice_id    import VoiceID
from knowledge   import KnowledgeBase

# ── Constants ───────────────────────────────────────────
SAMPLE_RATE  = 8_000
SILENCE      = 2048
FPS          = 30
NOISE_FLOOR  = 80

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

# ── Color pairs ─────────────────────────────────────────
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


# ══════════════════════════════════════════════════════════
class MicMonitor:

    def __init__(self, port: str):
        self.port   = port
        self.ser: serial.Serial | None = None
        self._lock  = threading.Lock()

        # ── Audio buffers ──────────────────────────────
        # user_samples:  live ADC stream from Pico (user voice)
        # agent_samples: synthetic waveform from speaker (agent voice)
        self.user_samples: collections.deque[int]  = collections.deque(maxlen=16_000)
        self.recorded:     list[int]               = []
        self.recording     = False
        self.user_vol_pct  = 0.0

        # agent_samples is owned by the Speaker instance (set in connect)
        self.agent_samples: collections.deque[int] = collections.deque(maxlen=8_000)

        # ── State ──────────────────────────────────────
        self.running    = True
        self.mic_alive  = False
        self.status     = "Connecting..."

        # Recordings list [{name, path, duration, text}]
        self.recordings: list[dict] = []
        self.selected   = 0
        self._load_existing_recordings()

        # Pipeline state
        self.transcribing   = False
        self.agent_thinking = False   # LLM is generating
        self.spinner_frame  = 0
        self._pending_text: str | None = None   # finished transcription
        self._pending_reply: str | None = None  # finished LLM response

        # Conversation history [{role: "you"|"mX", text: str}]
        self.conversation: list[dict] = []

        # Backends (lazy — assigned in connect())
        self._agent   = None
        self._speaker = None
        self._voice_id = VoiceID()
        self._kb       = KnowledgeBase()

        # Current identified speaker
        self.speaker_name: str | None = None
        self.speaker_conf: float      = 0.0

        # Enrollment mode state
        self._enrolling     = False
        self._enroll_name   = ""

    # ── Pre-load existing WAV files ──────────────────────
    def _load_existing_recordings(self):
        """Scan the monitor directory for previously saved rec_*.wav files."""
        rec_dir = os.path.dirname(os.path.abspath(__file__))
        paths   = sorted(glob.glob(os.path.join(rec_dir, "rec_*.wav")))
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
                "name":     os.path.basename(path),
                "path":     path,
                "duration": duration,
                "text":     text,
            })
        if self.recordings:
            self.selected = len(self.recordings) - 1

    # ── Connect ─────────────────────────────────────────
    def connect(self) -> bool:
        self._agent   = get_agent()
        self._speaker = get_speaker()
        # wire speaker's sample buffer to our agent display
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
                    self.status = "Streaming"
                    return True
            self.status = "No MIC_READY — is the Pico connected?"
            return False
        except serial.SerialException as e:
            self.status = f"Serial error: {e}"
            return False

    # ── Reader thread (Pico → user_samples) ─────────────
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
                self.status    = "Stream ended"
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
                    if self.recording:
                        self.recorded.append(sample)
            with self._lock:
                if len(self.user_samples) >= 64:
                    recent = list(self.user_samples)[-64:]
                    rms    = math.sqrt(sum((s - SILENCE)**2 for s in recent) / 64)
                    gated  = max(0.0, rms - NOISE_FLOOR)
                    self.user_vol_pct = min(100.0, gated / (SILENCE / 2) * 100)

    # ── Save WAV ─────────────────────────────────────────
    def save_wav(self) -> str:
        with self._lock:
            data = list(self.recorded)
        if not data:
            return "Nothing recorded"
        filename = f"rec_{int(time.time())}.wav"
        path     = os.path.join(os.path.dirname(__file__), filename)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SAMPLE_RATE)
            for s in data:
                signed = max(-32768, min(32767, int((s - SILENCE) / SILENCE * 32767)))
                wf.writeframes(struct.pack("<h", signed))
        duration = len(data) / SAMPLE_RATE
        self.recordings.append({"name": filename, "path": path,
                                 "duration": duration, "text": None})
        self.selected = len(self.recordings) - 1
        return f"Saved {filename} ({duration:.1f}s)"

    def stop_stream(self):
        if self.ser and self.mic_alive:
            try: self.ser.write(b"s"); self.ser.flush()
            except Exception: pass

    # ── Pipeline: STT → LLM → TTS ───────────────────────
    def _pipeline_worker(self, entry: dict):
        """Runs in background thread: transcribe → LLM → speak."""

        # Stage 1: STT
        stt = get_transcriber()
        try:
            text = stt.transcribe(entry["path"]) or "(no speech detected)"
            lang = getattr(stt, "last_language", "en")
        except Exception as e:
            text, lang = f"(transcription error: {e})", "en"
        entry["text"] = text

        txt_path = entry["path"].replace(".wav", ".txt")
        with open(txt_path, "w") as f:
            f.write(text + "\n")

        # Stage 1b: Voice identification
        name, conf = self._voice_id.identify(entry["path"])
        self.speaker_name = name
        self.speaker_conf = conf
        display_name = name if name else "unknown"

        self._pending_text = text
        self.conversation.append({"role": display_name, "text": text})

        # Stage 1c: Inject knowledge base context into agent
        self._kb.reload()
        self._agent.set_context(self._kb.context_for(name))

        # Stage 2: LLM
        self.transcribing   = False
        self.agent_thinking = True
        try:
            reply = self._agent.chat(text)
        except Exception as e:
            reply = f"(agent error: {e})"
        self._pending_reply = reply
        self.conversation.append({"role": "mX", "text": reply})
        self.agent_thinking = False

        # Stage 3: TTS — speak in the same language the user spoke
        self._speaker.speak(reply, lang=lang)
        self.status = "Ready"

    def start_pipeline(self):
        if not self.recordings:
            self.status = "No recording — press [r] then [s]"
            return
        if self.transcribing or self.agent_thinking:
            return
        if self.recording:
            self.recording = False
            self.save_wav()
        entry = self.recordings[self.selected]
        self.transcribing = True
        self.status       = "Transcribing..."
        t = threading.Thread(target=self._pipeline_worker, args=(entry,), daemon=True)
        t.start()

    def clear_conversation(self):
        self.conversation.clear()
        if self._agent:
            self._agent.reset()
        self.status = "Conversation cleared"

    # ── Draw: waveform ───────────────────────────────────
    def _draw_wave(self, stdscr, samples: collections.deque, top: int,
                   height: int, width: int, color_low: int, color_hi: int):
        if height < 2:
            return
        mid = top + height // 2
        for col in range(width):
            try: stdscr.addch(mid, col, "·", curses.color_pair(C_DIM))
            except curses.error: pass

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

    # ── Draw: enrollment overlay ────────────────────────
    def _draw_enroll_overlay(self, stdscr, h: int, w: int):
        """Centered modal box for voice enrollment input."""
        box_w = min(60, w - 4)
        box_h = 7
        bx    = max(0, (w - box_w) // 2)
        by    = max(0, (h - box_h) // 2)

        # Shadow / background fill
        for r in range(by, by + box_h):
            try:
                stdscr.addstr(r, bx, " " * box_w,
                              curses.color_pair(C_SEL))
            except curses.error:
                pass

        # Box border
        top_border = "╔" + "═" * (box_w - 2) + "╗"
        bot_border = "╚" + "═" * (box_w - 2) + "╝"
        mid_border = "║" + " " * (box_w - 2) + "║"
        sep_border = "╠" + "═" * (box_w - 2) + "╣"
        try:
            stdscr.addstr(by,     bx, top_border[:w-bx-1], curses.color_pair(C_LABEL) | curses.A_BOLD)
            stdscr.addstr(by + 6, bx, bot_border[:w-bx-1], curses.color_pair(C_LABEL) | curses.A_BOLD)
            for r in range(by + 1, by + 6):
                stdscr.addstr(r, bx, mid_border[:w-bx-1], curses.color_pair(C_LABEL) | curses.A_BOLD)
            stdscr.addstr(by + 4, bx, sep_border[:w-bx-1], curses.color_pair(C_LABEL) | curses.A_BOLD)
        except curses.error:
            pass

        # Title
        title = "  Enroll Voice  "
        try:
            stdscr.addstr(by + 1, bx + (box_w - len(title)) // 2, title,
                          curses.color_pair(C_LABEL) | curses.A_BOLD | curses.A_REVERSE)
        except curses.error:
            pass

        # Which recording is being enrolled
        if self.recordings:
            rec = self.recordings[self.selected]
            hint = f"  Recording: {rec['name']}  ({rec['duration']:.1f}s)"
            try:
                stdscr.addstr(by + 2, bx + 2, hint[:box_w - 4],
                              curses.color_pair(C_DIM))
            except curses.error:
                pass

        # Name input field
        field_w = box_w - 14
        cursor  = "█" if int(time.time() * 2) % 2 == 0 else " "
        field   = (self._enroll_name + cursor)[:field_w].ljust(field_w)
        try:
            stdscr.addstr(by + 3, bx + 2, " Name: ",
                          curses.color_pair(C_CYAN) | curses.A_BOLD)
            stdscr.addstr(by + 3, bx + 9, field[:box_w - 11],
                          curses.color_pair(C_LOW) | curses.A_BOLD)
        except curses.error:
            pass

        # Instructions
        hint2 = "  Enter → save      Esc → cancel"
        try:
            stdscr.addstr(by + 5, bx + 2, hint2[:box_w - 4],
                          curses.color_pair(C_DIM))
        except curses.error:
            pass

    # ── Draw: volume bar ─────────────────────────────────
    def _draw_vol_bar(self, stdscr, row: int, width: int,
                      vol: float, label: str, is_active: bool, color: int):
        bw     = max(1, width - len(label) - 10)
        filled = int(bw * vol / 100)
        try: stdscr.addstr(row, 0, label, curses.color_pair(color) | curses.A_BOLD)
        except curses.error: pass
        x = len(label)
        for i in range(bw):
            pair = C_LOW if i/bw < 0.5 else (C_MID if i/bw < 0.8 else C_HIGH)
            if color == C_AGENT:  # agent always magenta
                pair = C_AGENT
            ch = "█" if i < filled else "░"
            try: stdscr.addch(row, x + i, ch, curses.color_pair(pair))
            except curses.error: pass
        tag = f" {int(vol):3d}%"
        if is_active:
            tag += "  ●"
        try:
            stdscr.addstr(row, x + bw, tag,
                          curses.color_pair(color) | curses.A_BOLD)
        except curses.error:
            pass

    # ── Draw: conversation panel ─────────────────────────
    def _draw_conversation(self, stdscr, top: int, height: int, width: int):
        if height < 1:
            return
        # Show last `height` lines of conversation
        lines = []
        for msg in self.conversation:
            who  = msg["role"]
            text = msg["text"]
            is_agent = (who == "mX")
            label  = "mX" if is_agent else who
            prefix = f"  {label} › "
            col    = C_BUBBLE if is_agent else C_YOU
            # word-wrap
            avail = width - len(prefix) - 1
            words, line = text.split(), []
            for w in words:
                if sum(len(x)+1 for x in line) + len(w) > avail:
                    lines.append((col, prefix + " ".join(line)))
                    prefix = " " * len(prefix)  # continuation indent
                    line   = [w]
                else:
                    line.append(w)
            if line:
                lines.append((col, prefix + " ".join(line)))

        # Spinner / thinking indicator appended as last line
        if self.transcribing:
            spin = SPINNER[self.spinner_frame % len(SPINNER)]
            lines.append((C_CYAN, f"  {spin}  transcribing..."))
        elif self.agent_thinking:
            spin = SPINNER[self.spinner_frame % len(SPINNER)]
            lines.append((C_AGENT, f"  {spin}  mX thinking..."))
        elif self._speaker and self._speaker.is_speaking():
            lines.append((C_AGENT, "  ♪  mX speaking..."))

        visible = lines[-height:] if len(lines) > height else lines
        for i, (col, text) in enumerate(visible):
            try:
                stdscr.addstr(top + i, 0, text[:width - 1], curses.color_pair(col))
            except curses.error:
                pass

    # ── Main UI loop ─────────────────────────────────────
    def run_ui(self, stdscr):
        curses.curs_set(0)
        stdscr.nodelay(True)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(C_LOW,    curses.COLOR_GREEN,    -1)
        curses.init_pair(C_MID,    curses.COLOR_YELLOW,   -1)
        curses.init_pair(C_HIGH,   curses.COLOR_RED,      -1)
        curses.init_pair(C_CYAN,   curses.COLOR_CYAN,     -1)
        curses.init_pair(C_REC,    curses.COLOR_RED,      -1)
        curses.init_pair(C_LABEL,  curses.COLOR_YELLOW,   -1)
        curses.init_pair(C_DIM,    curses.COLOR_WHITE,    -1)
        curses.init_pair(C_SEL,    curses.COLOR_BLACK,    curses.COLOR_GREEN)
        curses.init_pair(C_AGENT,  curses.COLOR_MAGENTA,  -1)
        curses.init_pair(C_YOU,    curses.COLOR_BLUE,     -1)
        curses.init_pair(C_BUBBLE, curses.COLOR_CYAN,     -1)

        agent_vol = 0.0   # smoothed agent volume for display

        while self.running:
            # Collect pipeline results
            if self._pending_text is not None and not self.transcribing:
                self._pending_text = None
            if self._pending_reply is not None and not self.agent_thinking:
                self._pending_reply = None

            h, w = stdscr.getmaxyx()
            stdscr.erase()

            # ── Layout math ──────────────────────────────
            # Fixed rows: title(1) + 2×vol(2) + 3×div(3) + status(1) = 7
            # Variable: user_wave + agent_wave + convo
            avail      = max(0, h - 7)
            user_h     = max(3, int(avail * 0.40))
            agent_h    = max(2, int(avail * 0.25))
            convo_h    = max(1, avail - user_h - agent_h)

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
            title = f" mX  ·  {self.port}  ·  {SAMPLE_RATE} Hz  ·  llama3.2 "
            try:
                stdscr.addstr(ROW_TITLE, 0, title[:w-1].ljust(w-1),
                              curses.color_pair(C_LABEL) | curses.A_BOLD | curses.A_REVERSE)
            except curses.error: pass

            # ── User vol bar ──────────────────────────────
            rec_active = self.recording
            who = self.speaker_name or "?"
            conf_tag = f" ({int(self.speaker_conf*100)}%)" if self.speaker_name else ""
            if self.recording:
                dur = len(self.recorded) / SAMPLE_RATE
                label = f" {who}{conf_tag}  {dur:.1f}s ● "
            else:
                label = f" {who}{conf_tag}  "
            self._draw_vol_bar(stdscr, ROW_UVOL, w,
                               self.user_vol_pct, label, rec_active, C_YOU)

            # ── Dividers ──────────────────────────────────
            div = "─" * (w - 1)
            for dr in (ROW_DIV1, ROW_DIV2, ROW_DIV3):
                try: stdscr.addstr(dr, 0, div, curses.color_pair(C_LABEL))
                except curses.error: pass

            # ── User waveform ─────────────────────────────
            with self._lock:
                user_snap = self.user_samples
            self._draw_wave(stdscr, user_snap,
                            ROW_UWAVE, user_h, w - 1, C_LOW, C_MID)

            # ── Agent vol bar ─────────────────────────────
            # Smooth agent volume from speaker's sample buffer
            if self._speaker and self._speaker.is_speaking() and self.agent_samples:
                recent   = list(self.agent_samples)[-64:]
                rms      = math.sqrt(sum((s - SILENCE)**2 for s in recent) / len(recent))
                agent_vol = min(100.0, rms / (SILENCE / 2) * 100)
            else:
                agent_vol *= 0.85   # decay to zero
            label_a = "  mX  "
            self._draw_vol_bar(stdscr, ROW_AVOL, w,
                               agent_vol, label_a,
                               self._speaker.is_speaking() if self._speaker else False,
                               C_AGENT)

            # ── Agent waveform ────────────────────────────
            self._draw_wave(stdscr, self.agent_samples,
                            ROW_AWAVE, agent_h, w - 1, C_AGENT, C_HIGH)

            # ── Conversation ──────────────────────────────
            convo_rows = max(1, ROW_STATUS - ROW_CONVO)
            self._draw_conversation(stdscr, ROW_CONVO, convo_rows, w)

            # ── Status bar ────────────────────────────────
            ctrl  = " [r] rec  [s] save  [t] ask mX  [e] enroll  [c] clear  [j/k] select  [q] quit"
            badge = f"  {self.status} "
            try:
                stdscr.addstr(ROW_STATUS, 0, ctrl[:w-1], curses.color_pair(C_DIM))
                stdscr.addstr(ROW_STATUS, max(0, w - 1 - len(badge)), badge[:w-1],
                              curses.color_pair(C_CYAN))
            except curses.error: pass

            # ── Enrollment overlay (drawn last so it's on top) ──
            if self._enrolling:
                self._draw_enroll_overlay(stdscr, h, w)

            stdscr.refresh()
            if self.transcribing or self.agent_thinking:
                self.spinner_frame += 1

            # ── Keys ──────────────────────────────────────
            key = stdscr.getch()

            # Enrollment input mode intercepts all keys
            if self._enrolling:
                if key in (10, 13):   # Enter — save enrollment
                    name = self._enroll_name.strip()
                    if name and self.recordings:
                        entry = self.recordings[self.selected]
                        ok = self._voice_id.enroll(name, entry["path"])
                        if ok:
                            if not self._kb.get_person(name):
                                self._kb.set_person(name)   # create empty profile
                            self.status = f"Enrolled {name}"
                        else:
                            err = self._voice_id.last_error
                            self.status = ("Enrollment failed: " + err[:50]) if err else "Enrollment failed"
                    self._enrolling   = False
                    self._enroll_name = ""
                elif key == 27:       # Esc — cancel
                    self._enrolling   = False
                    self._enroll_name = ""
                    self.status = "Enrollment cancelled"
                elif key in (curses.KEY_BACKSPACE, 127):
                    self._enroll_name = self._enroll_name[:-1]
                elif 32 <= key <= 126:
                    self._enroll_name += chr(key)
            else:
                if key in (ord("q"), 3):
                    self.running = False
                elif key == ord("r"):
                    if not self.recording:
                        with self._lock: self.recorded.clear()
                        self.recording = True
                        self.status    = "Recording..."
                elif key == ord("s"):
                    if self.recording:
                        self.recording = False
                        self.status    = self.save_wav()
                elif key == ord("t"):
                    self.start_pipeline()
                elif key == ord("e"):
                    if self.recordings:
                        self._enrolling   = True
                        self._enroll_name = ""
                        self.status       = "Enrolling..."
                    else:
                        self.status = "Record something first"
                elif key == ord("c"):
                    self.clear_conversation()
                elif key in (ord("k"), curses.KEY_UP):
                    self.selected = max(0, self.selected - 1)
                elif key in (ord("j"), curses.KEY_DOWN):
                    self.selected = min(len(self.recordings) - 1, self.selected + 1)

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
        print(f"Failed: {mon.status}")
        sys.exit(1)

    threading.Thread(target=mon._reader, daemon=True).start()
    try:
        curses.wrapper(mon.run_ui)
    except KeyboardInterrupt:
        pass
    finally:
        mon.running = False
        mon.stop_stream()
        if mon.ser: mon.ser.close()

    if mon.recording or mon.recorded:
        print(f"\nAuto-saved: {mon.save_wav()}")
    for msg in mon.conversation:
        print(f"  {msg['role']:>3} › {msg['text']}")
    print("Done.")


if __name__ == "__main__":
    main()
