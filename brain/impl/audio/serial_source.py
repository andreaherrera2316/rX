# impl/audio/serial_source.py — drone-pico USB serial source (Mac dev mode)
#
# Invokes the Pico mic ("maquina de la chamba, yo te invoco"),
# reads 16-bit ADC samples, and delivers them as if they came from
# an Ear peripheral over TCP. Same pipeline, different wire.

from __future__ import annotations

import asyncio
import struct
import time
from typing import Callable

from interfaces.audio_source import IAudioSource

PERIPHERAL_ID   = "drone_pico"
PERIPHERAL_TYPE = "ear"
AUDIO_FORMAT    = "pcm_16bit_8khz"
INVOKE_CMD      = b"maquina de la chamba, yo te invoco\r"
CHUNK_SIZE      = 64    # bytes (32 samples × 2 bytes)


class SerialAudioSource(IAudioSource):
    """
    Reads audio from drone-pico over USB serial.

    Invokes the mic command, waits for MIC_READY, then streams
    16-bit little-endian samples until MIC_DONE or stop() is called.
    """

    def __init__(self, port: str, baud: int = 115_200):
        self._port    = port
        self._baud    = baud
        self._running = False

        self._on_chunk:      Callable | None = None
        self._on_connect:    Callable | None = None
        self._on_disconnect: Callable | None = None

    async def start(self, on_chunk, on_connect, on_disconnect) -> None:
        self._on_chunk      = on_chunk
        self._on_connect    = on_connect
        self._on_disconnect = on_disconnect
        self._running       = True

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._run_serial)

    def stop(self) -> None:
        self._running = False

    def _run_serial(self) -> None:
        import serial
        try:
            ser = serial.Serial(self._port, self._baud, timeout=2)
        except Exception as e:
            print(f"[serial] cannot open {self._port}: {e}")
            return

        time.sleep(1.0)
        ser.reset_input_buffer()
        ser.write(INVOKE_CMD)
        ser.flush()

        deadline = time.monotonic() + 8.0
        ready = False
        while time.monotonic() < deadline:
            if b"MIC_READY" in ser.readline():
                ready = True
                break

        if not ready:
            print(f"[serial] MIC_READY timeout on {self._port}")
            ser.close()
            return

        self._on_connect(PERIPHERAL_ID, PERIPHERAL_TYPE, AUDIO_FORMAT)
        buf = bytearray()

        while self._running:
            try:
                chunk = ser.read(CHUNK_SIZE)
            except Exception:
                break
            if not chunk:
                continue
            buf.extend(chunk)
            if b"MIC_DONE" in buf:
                break
            # Emit complete pairs of bytes as raw PCM
            while len(buf) >= 2:
                self._on_chunk(PERIPHERAL_ID, bytes(buf[:2]), AUDIO_FORMAT)
                buf = buf[2:]

        # Send stop signal if still running
        try:
            ser.write(b"s")
            ser.flush()
        except Exception:
            pass
        ser.close()
        self._on_disconnect(PERIPHERAL_ID)
