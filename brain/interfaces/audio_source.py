# interfaces/audio_source.py
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Callable


class IAudioSource(ABC):
    """
    Where audio comes from. Brain doesn't know or care what's behind this.

    Implementations:
        TCPAudioSource    — Ear peripherals connecting over WiFi (Pi 4 production)
        SerialAudioSource — drone-pico over USB serial (Mac dev, hardware test)
        MacMicSource      — Mac microphone via sounddevice (Mac dev, no hardware)
        FileAudioSource   — inject a WAV file (testing)

    Callbacks:
        on_chunk(pid, data, fmt)      — raw PCM bytes received
        on_connect(pid, ptype, fmt)   — peripheral announced itself
        on_disconnect(pid)            — peripheral gone
    """

    @abstractmethod
    async def start(
        self,
        on_chunk:      Callable[[str, bytes, str], None],
        on_connect:    Callable[[str, str, str], None],
        on_disconnect: Callable[[str], None],
    ) -> None:
        """Start receiving audio. Runs until stop() is called."""
        ...

    @abstractmethod
    def stop(self) -> None:
        """Signal the source to stop. start() should return shortly after."""
        ...
