# impl/events/curses_bus.py — terminal UI as an event subscriber
#
# Same aesthetic as host/mic_monitor/monitor.py but driven entirely by events.
# The Brain doesn't know this exists. It just emits events; this draws them.
#
# Layout:
#   ┌─ title bar ─────────────────────── [ state badge ] ─┐
#   │ peripherals line                                      │
#   ├───────────────────────────────────────────────────────┤
#   │ conversation  (scrolling, most recent at bottom)      │
#   ├───────────────────────────────────────────────────────┤
#   │ status bar                                            │
#   └───────────────────────────────────────────────────────┘

from __future__ import annotations

import collections
import threading
import time

from interfaces.event_bus import (IEventBus, PeripheralConnected,
    PeripheralDisconnected, Transcription, StateChange,
    ReplyComplete, TTSSpeaking, TTSInterrupted, ReplyStarted)

FPS = 20

# Colour pair indices
C_TITLE  = 1
C_STATE  = 2
C_YOU    = 3
C_MAX    = 4
C_DIM    = 5
C_WARN   = 6
C_PERIPH = 7

STATE_COLOURS = {
    "LISTENING":  C_DIM,
    "CAPTURING":  C_WARN,
    "PROCESSING": C_STATE,
    "SPEAKING":   C_MAX,
}


class CursesEventBus(IEventBus):
    """
    Draws a live terminal UI by subscribing to Brain events.
    start() launches the curses loop in a daemon thread.
    """

    def __init__(self):
        self._lock       = threading.Lock()
        self._state      = "LISTENING"
        self._peripherals: dict[str, str] = {}   # pid → ptype
        self._conversation: list[tuple[str, str]] = []  # (role, text)
        self._current_reply = ""   # accumulate Max's current reply
        self._running    = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._running = True
        self._thread  = threading.Thread(target=self._run_curses, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)

    def emit(self, event) -> None:
        with self._lock:
            match event:
                case StateChange(state=s):
                    self._state = s

                case PeripheralConnected(pid=pid, ptype=ptype):
                    self._peripherals[pid] = ptype

                case PeripheralDisconnected(pid=pid):
                    self._peripherals.pop(pid, None)

                case Transcription(speaker=spk, text=text):
                    label = spk or "unknown"
                    self._conversation.append((label, text))
                    if len(self._conversation) > 200:
                        self._conversation = self._conversation[-200:]

                case ReplyStarted():
                    self._current_reply = ""

                case ReplyComplete(text=text):
                    self._conversation.append(("Max", text))
                    self._current_reply = ""
                    if len(self._conversation) > 200:
                        self._conversation = self._conversation[-200:]

                case TTSInterrupted():
                    if self._current_reply:
                        self._conversation.append(
                            ("Max", self._current_reply + " [interrupted]"))
                    self._current_reply = ""

    # ── Curses drawing ────────────────────────────────────────────────────────

    def _run_curses(self) -> None:
        import curses
        try:
            curses.wrapper(self._draw_loop)
        except Exception as e:
            print(f"[curses] error: {e}")

    def _draw_loop(self, stdscr) -> None:
        import curses
        curses.curs_set(0)
        stdscr.nodelay(True)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(C_TITLE,  curses.COLOR_YELLOW,  -1)
        curses.init_pair(C_STATE,  curses.COLOR_CYAN,    -1)
        curses.init_pair(C_YOU,    curses.COLOR_BLUE,    -1)
        curses.init_pair(C_MAX,    curses.COLOR_MAGENTA, -1)
        curses.init_pair(C_DIM,    curses.COLOR_WHITE,   -1)
        curses.init_pair(C_WARN,   curses.COLOR_YELLOW,  -1)
        curses.init_pair(C_PERIPH, curses.COLOR_GREEN,   -1)

        while self._running:
            h, w = stdscr.getmaxyx()
            stdscr.erase()

            with self._lock:
                state       = self._state
                peripherals = dict(self._peripherals)
                convo       = list(self._conversation)

            # ── Title bar ─────────────────────────────────
            title = "  Max (mX)  ·  brain monitor  "
            try:
                stdscr.addstr(0, 0, title[:w - 1].ljust(w - 1),
                              curses.color_pair(C_TITLE) | curses.A_BOLD | curses.A_REVERSE)
            except curses.error:
                pass

            # ── State badge (right-aligned in title bar) ──
            badge_text  = f" {state} "
            badge_color = STATE_COLOURS.get(state, C_DIM)
            badge_x     = max(0, w - 1 - len(badge_text))
            try:
                stdscr.addstr(0, badge_x, badge_text[:w - 1],
                              curses.color_pair(badge_color) | curses.A_BOLD | curses.A_REVERSE)
            except curses.error:
                pass

            # ── Peripherals line ──────────────────────────
            if peripherals:
                periph_str = "  " + "  ·  ".join(
                    f"{pid} ({ptype})" for pid, ptype in peripherals.items())
            else:
                periph_str = "  no peripherals connected"
            try:
                stdscr.addstr(1, 0, periph_str[:w - 1],
                              curses.color_pair(C_PERIPH))
            except curses.error:
                pass

            # ── Divider ───────────────────────────────────
            div = "─" * (w - 1)
            try:
                stdscr.addstr(2, 0, div, curses.color_pair(C_DIM))
            except curses.error:
                pass

            # ── Conversation ──────────────────────────────
            convo_top    = 3
            status_row   = h - 1
            convo_height = max(1, status_row - convo_top - 1)

            lines = []
            for role, text in convo:
                is_max  = role == "Max"
                prefix  = f"  {role} › "
                color   = C_MAX if is_max else C_YOU
                avail   = w - len(prefix) - 1
                words, line = text.split(), []
                for word in words:
                    if sum(len(x) + 1 for x in line) + len(word) > avail:
                        lines.append((color, prefix + " ".join(line)))
                        prefix = " " * len(prefix)
                        line   = [word]
                    else:
                        line.append(word)
                if line:
                    lines.append((color, prefix + " ".join(line)))

            visible = lines[-convo_height:] if len(lines) > convo_height else lines
            for i, (color, text) in enumerate(visible):
                try:
                    stdscr.addstr(convo_top + i, 0, text[:w - 1],
                                  curses.color_pair(color))
                except curses.error:
                    pass

            # ── Status bar ────────────────────────────────
            hint = "  [q] quit"
            try:
                stdscr.addstr(status_row, 0, hint[:w - 1],
                              curses.color_pair(C_DIM))
            except curses.error:
                pass

            stdscr.refresh()

            key = stdscr.getch()
            if key in (ord("q"), 3):
                self._running = False
                break

            time.sleep(1 / FPS)
