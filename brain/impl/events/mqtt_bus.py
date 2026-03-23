# impl/events/mqtt_bus.py — publish brain events to MQTT topics
#
# Topic map:
#   max/state              StateChange.state
#   max/heard              Transcription  (JSON)
#   max/said               ReplyComplete  (JSON)
#   max/peripherals/+      PeripheralConnected / PeripheralDisconnected
#   max/audio/+/level      AudioLevel.vol_pct

from __future__ import annotations
import json
from interfaces.event_bus import (IEventBus, PeripheralConnected,
    PeripheralDisconnected, Transcription, StateChange,
    ReplyComplete, AudioLevel, TTSInterrupted)


class MQTTEventBus(IEventBus):
    """Publishes events to MQTT. Requires paho-mqtt."""

    def __init__(self, host: str = "localhost", port: int = 1883):
        self._host   = host
        self._port   = port
        self._client = None

    def start(self) -> None:
        if self._client is not None:
            return  # already connected
        try:
            import paho.mqtt.client as mqtt  # type: ignore
            self._client = mqtt.Client()
            self._client.connect(self._host, self._port, keepalive=60)
            self._client.loop_start()
            print(f"[mqtt] connected to {self._host}:{self._port}")
        except Exception as e:
            print(f"[mqtt] not available: {e}")
            self._client = None

    def stop(self) -> None:
        if self._client:
            self._client.loop_stop()
            self._client.disconnect()

    def emit(self, event) -> None:
        if not self._client:
            return
        try:
            match event:
                case StateChange(state=s):
                    self._pub("max/state", s)
                case Transcription() as t:
                    self._pub("max/heard", json.dumps({
                        "pid": t.pid, "text": t.text, "lang": t.lang,
                        "speaker": t.speaker, "confidence": t.confidence,
                    }))
                case ReplyComplete() as r:
                    self._pub("max/said", json.dumps(
                        {"text": r.text, "lang": r.lang}))
                case PeripheralConnected() as p:
                    self._pub(f"max/peripherals/{p.pid}",
                              json.dumps({"connected": True, "type": p.ptype,
                                          "fmt": p.fmt}))
                case PeripheralDisconnected() as p:
                    self._pub(f"max/peripherals/{p.pid}",
                              json.dumps({"connected": False}))
                case AudioLevel() as a:
                    self._pub(f"max/audio/{a.pid}/level",
                              json.dumps({"vol_pct": round(a.vol_pct, 1)}))
                case TTSInterrupted():
                    self._pub("max/state", "INTERRUPTED")
        except Exception as e:
            print(f"[mqtt] emit error: {e}")

    def subscribe(self, topic: str, callback) -> None:
        """Subscribe to an MQTT topic with a callback(client, userdata, msg)."""
        if not self._client:
            return
        self._client.subscribe(topic)
        self._client.message_callback_add(topic, callback)
        print(f"[mqtt] subscribed to {topic}")

    def publish(self, topic: str, payload: str) -> None:
        """Publish a message to an MQTT topic."""
        if self._client:
            self._client.publish(topic, payload, qos=0, retain=False)

    def _pub(self, topic: str, payload: str) -> None:
        self._client.publish(topic, payload, qos=0, retain=False)
