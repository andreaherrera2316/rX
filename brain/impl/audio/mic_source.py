# impl/audio/mic_source.py — Mac microphone source (no hardware needed)
#
# Reads from the system microphone via sounddevice.
# Converts float32 → 16-bit signed PCM to match the pipeline's expected format.
# Ideal for Mac dev: run mac_main.py and talk directly to Max.
#
# Install: pip install sounddevice

from __future__ import annotations

import asyncio
import struct
from typing import Callable

from interfaces.audio_source import IAudioSource

PERIPHERAL_ID   = "mac_mic"
PERIPHERAL_TYPE = "ear"
AUDIO_FORMAT    = "pcm_16bit_8khz"
SAMPLE_RATE     = 8_000
BLOCK_SIZE      = 256   # samples per callback


class MacMicSource(IAudioSource):
    """Capture from Mac system microphone via sounddevice."""

    def __init__(self, device=None):
        self._device  = device   # None = system default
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
        await loop.run_in_executor(None, self._run)

    def stop(self) -> None:
        self._running = False

    def _run(self) -> None:
        try:
            import sounddevice as sd
        except ImportError:
            print("[mic] sounddevice not installed — pip install sounddevice")
            return

        self._on_connect(PERIPHERAL_ID, PERIPHERAL_TYPE, AUDIO_FORMAT)

        def callback(indata, frames, time_info, status):
            if not self._running:
                raise sd.CallbackStop()
            # float32 → int16 PCM
            samples = (indata[:, 0] * 32767).astype("int16")
            raw     = struct.pack(f"<{len(samples)}h", *samples)
            self._on_chunk(PERIPHERAL_ID, raw, AUDIO_FORMAT)

        with sd.InputStream(
            samplerate = SAMPLE_RATE,
            channels   = 1,
            dtype      = "float32",
            blocksize  = BLOCK_SIZE,
            device     = self._device,
            callback   = callback,
        ):
            while self._running:
                import time
                time.sleep(0.1)

        self._on_disconnect(PERIPHERAL_ID)
