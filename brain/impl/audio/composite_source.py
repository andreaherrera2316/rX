# impl/audio/composite_source.py — run multiple audio sources concurrently
from __future__ import annotations

import asyncio
from typing import Callable

from interfaces.audio_source import IAudioSource


class CompositeAudioSource(IAudioSource):
    """Runs multiple IAudioSource implementations concurrently via asyncio.gather."""

    def __init__(self, sources: list[IAudioSource]):
        self._sources = sources

    async def start(self, on_chunk, on_connect, on_disconnect) -> None:
        await asyncio.gather(
            *(s.start(on_chunk, on_connect, on_disconnect)
              for s in self._sources))

    def stop(self) -> None:
        for s in self._sources:
            s.stop()
