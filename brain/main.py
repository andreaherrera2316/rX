#!/usr/bin/env python3
# main.py — Pi 4 composition root
#
# This is the ONLY file that knows we are running on a Raspberry Pi 4.
# It wires concrete implementations to interfaces and starts the brain.
#
# Peripheral wiring:
#   Audio source → CompositeAudioSource([TCPAudioSource, WebSocketAudioSource])
#   TTS          → CaptureTTS(PiperTTS) → EspeakTTS → NullTTS (cascade)
#   LLM          → OllamaLLM → NullLLM (cascade)
#   Memory       → MaxMemory (SQLite)
#   Events       → CompositeEventBus([MQTT, Print, WS, OLED])
#
# Usage:
#   python main.py [--config config.json]

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path


def load_config(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Max brain (Pi 4)")
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"[main] config not found: {config_path}")
        sys.exit(1)

    config = load_config(str(config_path))
    print(f"[main] loaded config from {config_path}")

    # Change to brain directory so relative paths (memory/max.db, etc.) work
    os.chdir(Path(__file__).parent)

    # ── Memory ────────────────────────────────────────────────────────────────
    from memory.db import MaxMemory
    memory = MaxMemory(config["memory"]["db_path"])

    # ── Audio sources — TCP (Ear hardware) + WebSocket (phone) ───────────────
    from impl.audio.tcp_source       import TCPAudioSource
    from impl.audio.ws_source        import WebSocketAudioSource
    from impl.audio.composite_source import CompositeAudioSource

    audio_cfg = config["audio_server"]
    tcp_source = TCPAudioSource(host=audio_cfg["host"], port=audio_cfg["port"])

    ws_cfg    = config.get("websocket", {})
    ws_source = WebSocketAudioSource(
        host=ws_cfg.get("host", "0.0.0.0"),
        port=int(ws_cfg.get("port", 8080)),
        static_dir=ws_cfg.get("static_dir", "web/out"),
    )

    source = CompositeAudioSource([tcp_source, ws_source])

    # ── TTS — CaptureTTS wrapping Piper → espeak → NullTTS ──────────────────
    from impl.tts.piper_tts   import get_pi_tts
    from impl.tts.capture_tts import CaptureTTS

    tts_cfg = config.get("tts", {})
    raw_tts = get_pi_tts(models_dir=tts_cfg.get("models_dir", "/opt/max/tts"))
    tts = CaptureTTS(raw_tts, on_audio=ws_source.broadcast_tts_audio)

    # ── LLM — provider-aware: gemini | ollama (fallback) ────────────────────
    llm_cfg  = config.get("llm", {})
    provider = llm_cfg.get("provider", "ollama").lower()

    if provider == "gemini":
        from impl.llm.gemini import get_gemini_llm
        llm = get_gemini_llm(
            model   = llm_cfg.get("model",   "gemini-2.0-flash"),
            api_key = llm_cfg.get("api_key", os.getenv("GEMINI_API_KEY", "")),
        )
    else:
        from impl.llm.ollama import get_llm
        llm = get_llm(
            model = llm_cfg.get("model", "llama3.2"),
            host  = llm_cfg.get("host",  "http://localhost:11434"),
        )

    # ── Events — MQTT + Print + WebSocket + OLED (composite) ────────────────
    from impl.events.mqtt_bus      import MQTTEventBus
    from impl.events.print_bus     import PrintEventBus
    from impl.events.ws_bus        import WebSocketEventBus
    from impl.events.composite_bus import CompositeEventBus

    mqtt_cfg = config.get("mqtt", {})
    mqtt_host = os.getenv("MQTT_HOST") or mqtt_cfg.get("host", "localhost")
    mqtt_bus = MQTTEventBus(
        host=mqtt_host,
        port=int(mqtt_cfg.get("port", 1883)),
    )

    ws_event_bus = WebSocketEventBus(ws_source)

    oled_cfg = config.get("oled", {})
    buses = [mqtt_bus, PrintEventBus(), ws_event_bus]
    if oled_cfg.get("enabled", False):
        from impl.events.oled_bus import OLEDEventBus  # lazy: requires luma.oled
        oled_bus = OLEDEventBus(
            i2c_port=int(oled_cfg.get("i2c_port", 1)),
            i2c_address=int(oled_cfg.get("i2c_address", "0x3C"), 0),
            width=int(oled_cfg.get("width", 128)),
            height=int(oled_cfg.get("height", 64)),
        )
        buses.append(oled_bus)

    events = CompositeEventBus(buses)

    # ── Speaker ID — MFCC (torch-free) ──────────────────────────────────────
    from impl.speaker.mfcc_id import MFCCSpeakerID
    spk_cfg    = config.get("speaker_id", {})
    speaker_id = MFCCSpeakerID(
        profiles_dir = spk_cfg.get("profiles_dir", "memory/voices"),
        threshold    = float(spk_cfg.get("threshold", 0.80)),
    )

    # ── Gate — action permission layer ────────────────────────────────────
    from core.gate import Gate
    gate_cfg = config.get("gate", {})
    gate = Gate(memory=memory, events=events)
    print(f"[gate] {len(gate_cfg.get('api_tokens', {}))} API tokens, "
          f"{len(gate_cfg.get('devices', {}))} device allowlist entries")

    # ── Brain ────────────────────────────────────────────────────────────────
    from core.brain import Brain
    brain = Brain(
        source     = source,
        llm        = llm,
        tts        = tts,
        memory     = memory,
        events     = events,
        config     = config,
        speaker_id = speaker_id,
        gate       = gate,
    )

    # Wire text input from WebSocket → Pipeline
    ws_source.set_on_text(lambda pid, text, lang:
        brain._pipeline.process_text(text, lang, pid))

    # ── Workshop REST API ─────────────────────────────────────────────────────
    from impl.api.workshop_api import WorkshopAPI
    from core.transcriber import get_transcriber

    transcriber = get_transcriber(
        config.get("whisper", {}).get("model", "tiny"))

    brain_state = {"state": "LISTENING"}   # live-updated by events below
    workshop    = WorkshopAPI(
        llm         = llm,
        tts         = tts,
        transcriber = transcriber,
        speaker_id  = speaker_id,
        events      = events,
        brain_state = brain_state,
        mqtt        = mqtt_bus,
        gate        = gate,
        gate_config = gate_cfg,
    )
    ws_source.set_api_setup(workshop.setup)

    # ── MQTT speak listener — VPS relays "speak" commands to Pi speaker ─────
    from interfaces.gate import Identity
    mqtt_devices = gate_cfg.get("devices", {})

    def _on_mqtt_speak(client, userdata, msg):
        try:
            data = json.loads(msg.payload)
            text = data.get("text", "").strip()
            lang = data.get("lang", "en")
            if not text:
                return

            # Resolve identity from device field in payload
            device = data.get("device", "")
            device_role = mqtt_devices.get(device, "anonymous")
            ident = Identity(
                name=device if device_role != "anonymous" else None,
                role=device_role,
                source="device",
                pid=device or "mqtt",
            )
            result = gate.check("mqtt.speak", ident)
            if not result.allowed:
                return

            print(f"[mqtt] speak: {text[:60]}...")
            tts.speak(text, lang)
        except Exception as e:
            print(f"[mqtt] speak error: {e}")

    # Start MQTT early so we can subscribe before brain.run()
    mqtt_bus.start()
    mqtt_bus.subscribe("max/speak", _on_mqtt_speak)

    print("[main] Max brain starting")
    print(f"[main] TCP ears on {audio_cfg['host']}:{audio_cfg['port']}")
    print(f"[main] WebSocket + REST API on {ws_cfg.get('host', '0.0.0.0')}:{ws_cfg.get('port', 8080)}")
    await brain.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[main] shutting down")
