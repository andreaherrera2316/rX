# impl/audio/file_source.py — WAV file injection source (testing)
#
# Reads a WAV file and delivers it as audio chunks.
# The pipeline sees it exactly as if an Ear had connected and streamed.
# Use in tests and scripts — no hardware, no mic, fully deterministic.

from __future__ import annotations

import asyncio
import struct
import wave
from pathlib import Path
from typing import Callable

from interfaces.audio_source import IAudioSource

PERIPHERAL_ID   = "file_ear"
PERIPHERAL_TYPE = "ear"
CHUNK_BYTES     = 512   # bytes per delivery chunk (~32ms at 8kHz 16-bit)


class FileAudioSource(IAudioSource):
    """
    Injects a WAV file into the pipeline as if from an Ear peripheral.

    Supports:
        pcm_8bit_8khz   — 8-bit unsigned WAV (rare but valid)
        pcm_16bit_8khz  — 16-bit signed WAV (standard)

    After the file ends, on_disconnect is called and start() returns.
    For looping or blocking behaviour, set loop=True.
    """

    def __init__(
        self,
        wav_path: str | Path,
        pid:      str  = PERIPHERAL_ID,
        realtime: bool = False,   # if True, sleep between chunks to simulate live audio
        loop:     bool = False,   # if True, replay file indefinitely until stop()
    ):
        self._wav_path = Path(wav_path)
        self._pid      = pid
        self._realtime = realtime
        self._loop     = loop
        self._running  = False

        self._on_chunk:      Callable | None = None
        self._on_connect:    Callable | None = None
        self._on_disconnect: Callable | None = None

    async def start(self, on_chunk, on_connect, on_disconnect) -> None:
        self._on_chunk      = on_chunk
        self._on_connect    = on_connect
        self._on_disconnect = on_disconnect
        self._running       = True

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._run)

    def stop(self) -> None:
        self._running = False

    def _run(self) -> None:
        import time

        with wave.open(str(self._wav_path), "rb") as wf:
            sr    = wf.getframerate()
            sw    = wf.getsampwidth()
            nch   = wf.getnchannels()
            raw   = wf.readframes(wf.getnframes())

        # Determine format
        if sw == 1:
            fmt = "pcm_8bit_8khz"
        else:
            fmt = "pcm_16bit_8khz"

        self._on_connect(self._pid, PERIPHERAL_TYPE, fmt)

        while self._running:
            offset = 0
            while self._running and offset < len(raw):
                chunk = raw[offset : offset + CHUNK_BYTES]
                self._on_chunk(self._pid, chunk, fmt)
                offset += CHUNK_BYTES
                if self._realtime:
                    bytes_per_sec = sr * sw * nch
                    time.sleep(len(chunk) / bytes_per_sec)

            if not self._loop:
                break

        self._on_disconnect(self._pid)
