# tests/test_brain.py — Brain routing and lifecycle tests
#
# Tests that Brain correctly routes callbacks to the right places.
# No pipeline processing — just wiring.

import asyncio
import pytest

from core.brain import Brain
from interfaces.event_bus import (PeripheralConnected, PeripheralDisconnected,
                                   StateChange)
from conftest import (ControllableAudioSource, MockEventBus, MockLLM,
                      MockTTS, MockMemory, MockTranscriber, MockSpeakerID)


def make_brain(source, events):
    return Brain(
        source      = source,
        llm         = MockLLM(),
        tts         = MockTTS(),
        memory      = MockMemory(),
        events      = events,
        config      = {},
        transcriber = MockTranscriber(text=""),   # no utterances in routing tests
        speaker_id  = MockSpeakerID(),
    )


@pytest.mark.asyncio
async def test_brain_emits_peripheral_connected():
    source = ControllableAudioSource()
    events = MockEventBus()
    brain  = make_brain(source, events)

    task = asyncio.create_task(brain.run())
    await asyncio.sleep(0.05)

    source.connect("ear_01", "ear", "pcm_8bit_8khz")
    await asyncio.sleep(0.05)

    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass

    connected = events.of_type(PeripheralConnected)
    assert len(connected) == 1
    assert connected[0].pid   == "ear_01"
    assert connected[0].ptype == "ear"
    assert connected[0].fmt   == "pcm_8bit_8khz"


@pytest.mark.asyncio
async def test_brain_emits_peripheral_disconnected():
    source = ControllableAudioSource()
    events = MockEventBus()
    brain  = make_brain(source, events)

    task = asyncio.create_task(brain.run())
    await asyncio.sleep(0.05)

    source.connect("ear_01")
    await asyncio.sleep(0.05)
    source.disconnect("ear_01")
    await asyncio.sleep(0.05)

    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass

    assert events.of_type(PeripheralDisconnected)
    assert events.of_type(PeripheralDisconnected)[0].pid == "ear_01"


@pytest.mark.asyncio
async def test_brain_emits_initial_listening_state():
    source = ControllableAudioSource()
    events = MockEventBus()
    brain  = make_brain(source, events)

    task = asyncio.create_task(brain.run())
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass

    states = events.of_type(StateChange)
    assert any(s.state == "LISTENING" for s in states)


@pytest.mark.asyncio
async def test_brain_handles_multiple_ears():
    source = ControllableAudioSource()
    events = MockEventBus()
    brain  = make_brain(source, events)

    task = asyncio.create_task(brain.run())
    await asyncio.sleep(0.05)

    source.connect("ear_01", "ear", "pcm_8bit_8khz")
    source.connect("ear_02", "ear", "pcm_16bit_8khz")
    await asyncio.sleep(0.05)

    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass

    pids = {e.pid for e in events.of_type(PeripheralConnected)}
    assert pids == {"ear_01", "ear_02"}
