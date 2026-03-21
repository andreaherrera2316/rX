# impl/events/oled_bus.py — SSD1306 OLED display as an event subscriber
#
# Same architecture as curses_bus.py: thread-safe state + daemon render thread.
# Uses luma.oled for I2C SSD1306 (128x64). Graceful fallback if no hardware.
#
# Layout (128x64, ~21 chars per line at 6px font):
#   Line 0: Max · STATE
#   Line 1: peripherals
#   Line 2: ──────────────────
#   Line 3-6: conversation (last speaker + Max reply)
#   Line 7: status

from __future__ import annotations

import threading
import time
import textwrap

from interfaces.event_bus import (IEventBus, PeripheralConnected,
    PeripheralDisconnected, Transcription, StateChange,
    ReplyStarted, ReplyComplete, TTSInterrupted)


class OLEDEventBus(IEventBus):
    """
    Draws a live OLED display by subscribing to Brain events.
    start() launches the render loop in a daemon thread.
    Falls back gracefully if no OLED hardware is detected.
    """

    def __init__(self, i2c_port: int = 1, i2c_address: int = 0x3C,
                 width: int = 128, height: int = 64):
        self._i2c_port    = i2c_port
        self._i2c_address = i2c_address
        self._width       = width
        self._height      = height

        self._lock         = threading.Lock()
        self._state        = "LISTENING"
        self._peripherals: dict[str, str] = {}
        self._conversation: list[tuple[str, str]] = []
        self._current_reply = ""
        self._running      = False
        self._thread: threading.Thread | None = None
        self._available    = False

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run_display, daemon=True)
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
                    label = spk or "?"
                    self._conversation.append((label, text))
                    if len(self._conversation) > 50:
                        self._conversation = self._conversation[-50:]

                case ReplyStarted():
                    self._current_reply = ""

                case ReplyComplete(text=text):
                    self._conversation.append(("Max", text))
                    self._current_reply = ""
                    if len(self._conversation) > 50:
                        self._conversation = self._conversation[-50:]

                case TTSInterrupted():
                    if self._current_reply:
                        self._conversation.append(
                            ("Max", self._current_reply + "..."))
                    self._current_reply = ""

    # ── Display rendering ────────────────────────────────────────────────────

    def _run_display(self) -> None:
        try:
            from luma.core.interface.serial import i2c
            from luma.oled.device import ssd1306
            from luma.core.render import canvas
            from PIL import ImageFont

            serial = i2c(port=self._i2c_port, address=self._i2c_address)
            device = ssd1306(serial, width=self._width, height=self._height)
            self._available = True
            print(f"[oled] SSD1306 {self._width}x{self._height} on I2C")
        except Exception as e:
            print(f"[oled] not available: {e}")
            self._available = False
            return

        # Use default PIL font (small bitmap, ~6px wide)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 9)
        except Exception:
            font = ImageFont.load_default()

        chars_per_line = self._width // 6  # ~21 for 128px
        FPS = 10

        while self._running:
            with self._lock:
                state       = self._state
                peripherals = dict(self._peripherals)
                convo       = list(self._conversation)

            with canvas(device) as draw:
                y = 0
                line_h = 10

                # Line 0: title + state
                title = f"Max · {state}"
                draw.text((0, y), title[:chars_per_line], fill="white", font=font)
                y += line_h

                # Line 1: peripherals
                if peripherals:
                    pids = " · ".join(peripherals.keys())
                else:
                    pids = "no peers"
                draw.text((0, y), pids[:chars_per_line], fill="white", font=font)
                y += line_h

                # Divider
                draw.line([(0, y), (self._width, y)], fill="white")
                y += 2

                # Conversation area: fill remaining space
                convo_lines = []
                for role, text in convo:
                    prefix = f"{role}: "
                    wrapped = textwrap.wrap(
                        prefix + text, width=chars_per_line)
                    convo_lines.extend(wrapped)

                # How many lines fit?
                remaining_h = self._height - y
                max_lines = remaining_h // line_h
                visible = convo_lines[-max_lines:] if len(convo_lines) > max_lines else convo_lines

                for line in visible:
                    draw.text((0, y), line, fill="white", font=font)
                    y += line_h

            time.sleep(1 / FPS)
