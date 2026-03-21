#!/usr/bin/env python3
# host/terminal.py — Mac push-to-talk terminal for Max
#
# SPACE   — toggle push-to-talk (hold SPACE to record, release to process)
# Enter   — send typed text to brain
# q / ^C  — quit
#
# Audio path: mic → TCP port 5001 (PCM 16kHz int16)
#   PTT off → sends silence so VAD detects end-of-utterance
#   PTT on  → sends real mic audio
#
# Events path: WS port 8080/ws/events (JSON)
#   Drives state badge + conversation panel
#
# Text path: WS port 8080/ws/audio (JSON text frame)
#   Sends {"type": "text", "text": "..."} to brain
#
# Usage:
#   .venv/bin/python host/terminal.py
#   .venv/bin/python host/terminal.py --host 192.168.4.1

import argparse
import curses
import json
import math
import queue
import socket
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd
import websocket

SAMPLE_RATE   = 16000
CHUNK_FRAMES  = 1024
FORMAT_STR    = "pcm_16bit_16khz"
SILENCE_CHUNK = bytes(CHUNK_FRAMES * 2)   # all-zero int16 frames


# ── Shared state ──────────────────────────────────────────────────────────────

class State:
    def __init__(self):
        self._lock = threading.Lock()
        self.running      = True
        self.connected    = False      # TCP audio connected
        self.ws_ok        = False      # events WS connected
        self.brain_state  = "CONNECTING"
        self.ptt_active   = False
        self.vol_pct      = 0.0
        self.waveform     = deque(maxlen=60)

        # Conversation: list of {"role": "You"/"Max", "text": str}
        self.turns       : list[dict] = []
        self.cur_max     : str | None = None   # accumulating reply tokens

        # Text to send (fed by curses, consumed by ws_text_thread)
        self.text_queue  = queue.Queue()

    # ── Conversation helpers ─────────────────────────────────────────────────

    def add_you(self, text: str) -> None:
        with self._lock:
            self.turns.append({"role": "You", "text": text})

    def add_max_token(self, token: str) -> None:
        with self._lock:
            if self.cur_max is None:
                self.cur_max = token
            else:
                self.cur_max += token

    def finalize_max(self, full_text: str = "") -> None:
        with self._lock:
            text = full_text or self.cur_max or ""
            if text.strip():
                self.turns.append({"role": "Max", "text": text.strip()})
            self.cur_max = None

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "running":     self.running,
                "connected":   self.connected,
                "ws_ok":       self.ws_ok,
                "brain_state": self.brain_state,
                "ptt_active":  self.ptt_active,
                "vol_pct":     self.vol_pct,
                "waveform":    list(self.waveform),
                "turns":       list(self.turns),
                "cur_max":     self.cur_max,
            }

    def set(self, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(self, k, v)


# ── TCP audio thread ──────────────────────────────────────────────────────────

def audio_thread(state: State, host: str, port: int) -> None:
    """Connect to brain TCP port, stream PCM.  PTT off → silence."""
    while state.running:
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(8.0)
            sock.connect((host, port))
            sock.settimeout(None)

            hs = json.dumps({
                "id":     "mac-terminal",
                "format": FORMAT_STR,
                "type":   "mac",
            }) + "\n"
            sock.sendall(hs.encode())
            state.set(connected=True)

            audio_buf  = []
            buf_lock   = threading.Lock()

            def mic_callback(indata, frames, time_info, status):
                raw   = indata.tobytes()
                flat  = indata[:, 0].astype(np.float32)
                rms   = math.sqrt(float(np.mean(flat ** 2))) if len(flat) else 0.0
                vol   = min(100.0, rms / 32767 * 100 * 6)
                with state._lock:
                    state.vol_pct = vol
                    state.waveform.append(vol)
                with buf_lock:
                    audio_buf.append(raw)

            with sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1,
                dtype="int16", blocksize=CHUNK_FRAMES,
                callback=mic_callback,
            ):
                while state.running and state.connected:
                    with buf_lock:
                        chunks = audio_buf[:]
                        audio_buf.clear()

                    with state._lock:
                        ptt = state.ptt_active

                    for chunk in chunks:
                        sock.sendall(chunk if ptt else SILENCE_CHUNK)

                    time.sleep(0.02)

        except Exception as e:
            if state.running:
                pass  # reconnect silently
            state.set(connected=False)
            time.sleep(3.0)
        finally:
            if sock:
                try: sock.close()
                except: pass


# ── WS events thread ──────────────────────────────────────────────────────────

def events_thread(state: State, host: str, port: int) -> None:
    """Connect to /ws/events, update state from brain events."""
    url = f"ws://{host}:{port}/ws/events"

    def on_message(ws_app, message):
        try:
            evt = json.loads(message)
        except Exception:
            return
        etype = evt.get("type", "")

        if etype == "state":
            state.set(brain_state=evt.get("state", ""))

        elif etype == "transcription":
            text = evt.get("text", "").strip()
            if text:
                state.add_you(text)

        elif etype == "reply_token":
            state.add_max_token(evt.get("token", ""))

        elif etype == "reply_complete":
            state.finalize_max(evt.get("text", ""))

        elif etype == "tts_done" or etype == "tts_interrupted":
            # Make sure any streaming reply is flushed
            with state._lock:
                if state.cur_max:
                    state.turns.append({"role": "Max", "text": state.cur_max.strip()})
                    state.cur_max = None

    def on_open(ws_app):
        state.set(ws_ok=True)

    def on_close(ws_app, *_):
        state.set(ws_ok=False)

    def on_error(ws_app, error):
        state.set(ws_ok=False)

    while state.running:
        try:
            ws_app = websocket.WebSocketApp(
                url,
                on_message=on_message,
                on_open=on_open,
                on_close=on_close,
                on_error=on_error,
            )
            ws_app.run_forever(ping_interval=20, ping_timeout=10)
        except Exception:
            pass
        if state.running:
            time.sleep(3.0)


# ── WS text thread ────────────────────────────────────────────────────────────

def text_ws_thread(state: State, host: str, port: int) -> None:
    """
    Persistent WS connection to /ws/audio — used only for text commands.
    Consumes from state.text_queue and sends JSON text frames.
    """
    url = f"ws://{host}:{port}/ws/audio"
    ws_conn = None

    def connect():
        nonlocal ws_conn
        try:
            ws_conn = websocket.create_connection(url, timeout=8)
            hs = json.dumps({
                "id":     "mac-text",
                "format": "pcm_16bit_16khz",
                "type":   "mac",
            })
            ws_conn.send(hs)
        except Exception:
            ws_conn = None

    connect()

    while state.running:
        try:
            text = state.text_queue.get(timeout=0.5)
        except queue.Empty:
            # Check connection still alive
            if ws_conn is None or not ws_conn.connected:
                connect()
            continue

        if not text.strip():
            continue

        for attempt in range(2):
            if ws_conn is None or not ws_conn.connected:
                connect()
            if ws_conn is None:
                break
            try:
                ws_conn.send(json.dumps({
                    "type": "text",
                    "text": text,
                    "lang": "en",
                }))
                state.add_you(f"[text] {text}")
                break
            except Exception:
                ws_conn = None


# ── Curses renderer ───────────────────────────────────────────────────────────

BAR_CHARS = " ▁▂▃▄▅▆▇█"

STATE_COLOR = {
    "LISTENING":    2,
    "CAPTURING":    3,
    "PROCESSING":   4,
    "SPEAKING":     5,
    "DISCONNECTED": 6,
    "CONNECTING":   6,
}

ROLE_COLOR = {"You": 4, "Max": 2}


def _sparkline(values: list, width: int) -> str:
    if not values:
        return " " * width
    result = []
    for i in range(width):
        idx = int(i / width * len(values))
        v   = values[idx] if idx < len(values) else 0
        ci  = min(8, int(v / 100 * 8))
        result.append(BAR_CHARS[ci])
    return "".join(result)


def _vol_bar(pct: float, width: int) -> str:
    filled = int(pct / 100 * width)
    return "█" * filled + "░" * (width - filled)


def draw(stdscr, state: State) -> None:
    curses.curs_set(0)
    stdscr.nodelay(True)
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_WHITE,   -1)   # title / normal
    curses.init_pair(2, curses.COLOR_GREEN,   -1)   # listening / Max
    curses.init_pair(3, curses.COLOR_YELLOW,  -1)   # capturing / You
    curses.init_pair(4, curses.COLOR_CYAN,    -1)   # processing / input
    curses.init_pair(5, curses.COLOR_MAGENTA, -1)   # speaking
    curses.init_pair(6, curses.COLOR_RED,     -1)   # error
    curses.init_pair(7, curses.COLOR_WHITE,   -1)   # dim

    FPS   = 20
    typed = []

    # Track last PTT state to detect edge
    last_ptt = False

    while state.running:
        snap = state.snapshot()
        h, w = stdscr.getmaxyx()
        stdscr.erase()

        brain_state = snap["brain_state"]
        badge       = f" {brain_state} "
        badge_col   = STATE_COLOR.get(brain_state, 1)

        # ── Row 0: title bar ─────────────────────────────────────────────────
        try:
            stdscr.addstr(0, 0, "  Max  ·  terminal  ".ljust(w - 1),
                curses.color_pair(1) | curses.A_BOLD | curses.A_REVERSE)
            bx = max(0, w - 1 - len(badge))
            stdscr.addstr(0, bx, badge[:w-1],
                curses.color_pair(badge_col) | curses.A_BOLD | curses.A_REVERSE)
        except curses.error:
            pass

        # ── Row 1: connection + PTT hint ──────────────────────────────────────
        tcp_dot  = "●" if snap["connected"] else "○"
        ws_dot   = "●" if snap["ws_ok"]     else "○"
        ptt_hint = "  [● REC]" if snap["ptt_active"] else "  [SPACE: push to talk]"
        conn_str = f"  {tcp_dot} audio  {ws_dot} events{ptt_hint}"
        conn_col = 2 if snap["connected"] else 6
        ptt_col  = 3 if snap["ptt_active"] else 1
        try:
            stdscr.addstr(1, 0, f"  {tcp_dot} audio  {ws_dot} events",
                curses.color_pair(conn_col))
            offset = 2 + len(f"  {tcp_dot} audio  {ws_dot} events")
            stdscr.addstr(1, offset, ptt_hint[:w-offset-1],
                curses.color_pair(ptt_col) | (curses.A_BOLD if snap["ptt_active"] else 0))
        except curses.error:
            pass

        # ── Row 2: waveform sparkline ─────────────────────────────────────────
        spark_w = max(10, w - 4)
        spark   = _sparkline(snap["waveform"], spark_w)
        spark_col = 3 if snap["ptt_active"] else 7
        try:
            stdscr.addstr(2, 2, spark[:w-3], curses.color_pair(spark_col))
        except curses.error:
            pass

        # ── Row 3: volume bar ─────────────────────────────────────────────────
        bar_w  = max(10, w - 14)
        vol    = snap["vol_pct"]
        bar    = _vol_bar(vol, bar_w)
        try:
            stdscr.addstr(3, 2, f"mic  {bar}  {vol:4.0f}%"[:w-3],
                curses.color_pair(2))
        except curses.error:
            pass

        # ── Row 4: divider ────────────────────────────────────────────────────
        try:
            stdscr.addstr(4, 0, "─" * (w - 1), curses.color_pair(7))
        except curses.error:
            pass

        # ── Rows 5..h-4: conversation panel ──────────────────────────────────
        conv_top  = 5
        conv_bot  = h - 4
        conv_h    = max(0, conv_bot - conv_top)

        turns     = snap["turns"]
        cur_max   = snap["cur_max"]

        # Build display lines (wrap long turns)
        lines: list[tuple[str, int]] = []   # (text, color_pair)
        for turn in turns:
            role  = turn["role"]
            text  = turn["text"]
            col   = ROLE_COLOR.get(role, 1)
            label = f"  {role:<4} › "
            body  = text
            # Word-wrap
            max_body = w - len(label) - 1
            if max_body < 10:
                max_body = w - 3
                lines.append((f"{label}{body}"[:w-1], col))
            else:
                words    = body.split()
                row_text = label
                first    = True
                for word in words:
                    if first:
                        row_text += word
                        first = False
                    elif len(row_text) + 1 + len(word) <= w - 1:
                        row_text += " " + word
                    else:
                        lines.append((row_text, col))
                        row_text = " " * len(label) + word
                lines.append((row_text, col))

        # Streaming Max reply
        if cur_max:
            label = "  Max  › "
            text  = cur_max + "▌"
            lines.append((f"{label}{text}"[:w-1], 5))  # magenta while streaming

        # Pending transcription indicator (when PTT active and no turns yet,
        # or when CAPTURING state)
        if brain_state == "CAPTURING" and not cur_max:
            lines.append(("  You  › …listening…", 3))

        # Show last conv_h lines
        visible = lines[-conv_h:] if conv_h > 0 else []
        for i, (line, col) in enumerate(visible):
            try:
                stdscr.addstr(conv_top + i, 0, line[:w-1], curses.color_pair(col))
            except curses.error:
                pass

        # ── Row h-3: divider ──────────────────────────────────────────────────
        try:
            stdscr.addstr(h - 3, 0, "─" * (w - 1), curses.color_pair(7))
        except curses.error:
            pass

        # ── Row h-2: text input ───────────────────────────────────────────────
        input_str = "  › " + "".join(typed) + "▌"
        try:
            stdscr.addstr(h - 2, 0, input_str[:w-1], curses.color_pair(4))
        except curses.error:
            pass

        # ── Row h-1: help bar ─────────────────────────────────────────────────
        help_str = "  SPACE: talk  Enter: send text  q: quit"
        try:
            stdscr.addstr(h - 1, 0, help_str[:w-1], curses.color_pair(7))
        except curses.error:
            pass

        stdscr.refresh()

        # ── Key input ─────────────────────────────────────────────────────────
        key = stdscr.getch()
        if key in (ord("q"), 3):                          # q or Ctrl-C
            state.set(running=False)
            break
        elif key == ord(" "):                              # SPACE → toggle PTT
            with state._lock:
                state.ptt_active = not state.ptt_active
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            if typed:
                typed.pop()
        elif key == ord("\n"):
            text = "".join(typed).strip()
            if text:
                state.text_queue.put(text)
            typed.clear()
        elif 32 <= key <= 126 and chr(key) != " ":
            typed.append(chr(key))

        time.sleep(1 / FPS)


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Max push-to-talk terminal")
    parser.add_argument("--host", default="192.168.4.1")
    parser.add_argument("--tcp-port", type=int, default=5001,
                        help="Brain TCP audio port")
    parser.add_argument("--ws-port",  type=int, default=8080,
                        help="Brain WebSocket port (events + text)")
    args = parser.parse_args()

    state = State()

    threads = [
        threading.Thread(target=audio_thread,    args=(state, args.host, args.tcp_port), daemon=True),
        threading.Thread(target=events_thread,   args=(state, args.host, args.ws_port),  daemon=True),
        threading.Thread(target=text_ws_thread,  args=(state, args.host, args.ws_port),  daemon=True),
    ]
    for t in threads:
        t.start()

    try:
        curses.wrapper(lambda scr: draw(scr, state))
    except KeyboardInterrupt:
        pass
    finally:
        state.set(running=False)
        print("\n[terminal] bye")


if __name__ == "__main__":
    main()
