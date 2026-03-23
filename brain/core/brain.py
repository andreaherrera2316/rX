# core/brain.py — Brain: the composition target
#
# Brain knows nothing about concrete implementations.
# It wires interfaces together and routes data.
# The composition root (main.py / mac_main.py) decides what gets injected.

from __future__ import annotations

from interfaces.audio_source import IAudioSource
from interfaces.event_bus    import (IEventBus, PeripheralConnected,
                                     PeripheralDisconnected, StateChange)
from interfaces.llm          import ILLM
from interfaces.tts          import ITTS
from interfaces.memory       import IMemory
from interfaces.transcriber  import ITranscriber
from interfaces.speaker_id   import ISpeakerID
from interfaces.gate         import IGate

from core.pipeline  import Pipeline
from core.registry  import PeripheralRegistry


class Brain:
    """
    Max's brain. Accepts interfaces, owns nothing concrete.

    Args:
        source:      Where audio comes from
        llm:         Language model
        tts:         Text-to-speech
        memory:      Persistent storage
        events:      Observer bus — anything that wants to watch attaches here
        config:      Dict from config.json
        transcriber: STT — injectable for testing (created from config if None)
        speaker_id:  Speaker ID — injectable for testing (created from config if None)
    """

    def __init__(
        self,
        source:      IAudioSource,
        llm:         ILLM,
        tts:         ITTS,
        memory:      IMemory,
        events:      IEventBus,
        config:      dict,
        transcriber: ITranscriber | None = None,
        speaker_id:  ISpeakerID  | None = None,
        gate:        IGate       | None = None,
    ):
        self._source   = source
        self._events   = events
        self._registry = PeripheralRegistry()

        # Resolve defaults from config if not injected
        if transcriber is None:
            from core.transcriber import get_transcriber
            transcriber = get_transcriber(
                config.get("whisper", {}).get("model", "small"))

        if speaker_id is None:
            from core.speaker_id import VoiceID
            spk_cfg    = config.get("speaker_id", {})
            speaker_id = VoiceID(
                profiles_dir = spk_cfg.get("profiles_dir", "memory/voices"),
                threshold    = float(spk_cfg.get("threshold", 0.75)),
            )

        self._pipeline = Pipeline(
            llm         = llm,
            tts         = tts,
            memory      = memory,
            events      = events,
            transcriber = transcriber,
            speaker_id  = speaker_id,
            config      = config,
            gate        = gate,
        )

    async def run(self) -> None:
        """Start the brain. Runs until the audio source stops."""
        self._events.start()
        self._events.emit(StateChange(state="LISTENING"))
        print("[brain] running")
        try:
            await self._source.start(
                on_chunk      = self._on_chunk,
                on_connect    = self._on_connect,
                on_disconnect = self._on_disconnect,
            )
        finally:
            self._events.stop()

    # ── Routing ───────────────────────────────────────────────────────────────

    def _on_connect(self, pid: str, ptype: str, fmt: str) -> None:
        self._registry.register(pid, ptype, fmt)
        self._events.emit(PeripheralConnected(pid=pid, ptype=ptype, fmt=fmt))
        print(f"[brain] {pid} connected ({ptype}, {fmt})")

    def _on_disconnect(self, pid: str) -> None:
        self._registry.unregister(pid)
        self._pipeline.remove_ear(pid)
        self._events.emit(PeripheralDisconnected(pid=pid))
        print(f"[brain] {pid} disconnected")

    def _on_chunk(self, pid: str, data: bytes, fmt: str) -> None:
        self._pipeline.on_audio_chunk(pid, data, fmt)
