from __future__ import annotations
from interfaces.event_bus import (IEventBus, PeripheralConnected,
    PeripheralDisconnected, Transcription, ReplyComplete,
    StateChange, TTSInterrupted)

class PrintEventBus(IEventBus):
    """Logs meaningful events to stdout. Good for systemd journal and dev."""

    def emit(self, event) -> None:
        match event:
            case PeripheralConnected(pid=pid, ptype=ptype, fmt=fmt):
                print(f"[event] +{pid} ({ptype}, {fmt})")
            case PeripheralDisconnected(pid=pid):
                print(f"[event] -{pid}")
            case Transcription(speaker=spk, text=text, lang=lang, confidence=conf):
                name = f"{spk} ({conf:.0%})" if spk else "unknown"
                print(f"[event] {name}: {text!r} [{lang}]")
            case ReplyComplete(text=text):
                print(f"[event] Max: {text!r}")
            case StateChange(state=state):
                print(f"[event] → {state}")
            case TTSInterrupted():
                print("[event] interrupted")
            case _:
                pass   # AudioLevel, tokens etc — too noisy for print
