from __future__ import annotations
from interfaces.event_bus import IEventBus


class CompositeEventBus(IEventBus):
    """Fan-out: emits every event to all child buses simultaneously."""

    def __init__(self, buses: list[IEventBus]):
        self._buses = buses

    def emit(self, event) -> None:
        for bus in self._buses:
            try:
                bus.emit(event)
            except Exception as e:
                print(f"[event] bus error ({bus.__class__.__name__}): {e}")

    def start(self) -> None:
        for bus in self._buses:
            bus.start()

    def stop(self) -> None:
        for bus in self._buses:
            bus.stop()
