from interfaces.event_bus import IEventBus

class NullEventBus(IEventBus):
    """No-op. Use for headless mode or when events are unwanted."""
    def emit(self, event) -> None:
        pass
