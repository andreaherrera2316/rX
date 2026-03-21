# tests/test_event_bus.py — EventBus implementation tests

import pytest
from interfaces.event_bus    import StateChange, Transcription, ReplyComplete
from impl.events.null_bus    import NullEventBus
from impl.events.composite_bus import CompositeEventBus
from conftest import MockEventBus


def test_null_bus_accepts_anything():
    bus = NullEventBus()
    bus.emit(StateChange(state="LISTENING"))
    bus.emit(Transcription(pid="e", text="hi", lang="en",
                           speaker=None, confidence=0.0))
    # No exception = pass


def test_composite_routes_to_all_children():
    b1 = MockEventBus()
    b2 = MockEventBus()
    composite = CompositeEventBus([b1, b2])

    event = StateChange(state="CAPTURING")
    composite.emit(event)

    assert b1.events == [event]
    assert b2.events == [event]


def test_composite_continues_if_one_bus_raises():
    class BrokenBus(MockEventBus):
        def emit(self, event):
            raise RuntimeError("broken")

    good = MockEventBus()
    composite = CompositeEventBus([BrokenBus(), good])
    composite.emit(StateChange(state="LISTENING"))

    # Good bus still received the event
    assert len(good.events) == 1


def test_composite_start_stop_delegates():
    class TrackingBus(NullEventBus):
        started = stopped = False
        def start(self): self.started = True
        def stop(self):  self.stopped = True

    t = TrackingBus()
    composite = CompositeEventBus([t])
    composite.start()
    composite.stop()
    assert t.started and t.stopped


def test_mock_event_bus_of_type_filter():
    bus = MockEventBus()
    bus.emit(StateChange(state="LISTENING"))
    bus.emit(StateChange(state="CAPTURING"))
    bus.emit(ReplyComplete(text="hi", lang="en"))

    states  = bus.of_type(StateChange)
    replies = bus.of_type(ReplyComplete)

    assert len(states)  == 2
    assert len(replies) == 1
    assert replies[0].text == "hi"
