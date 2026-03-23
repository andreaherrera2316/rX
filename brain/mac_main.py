#!/usr/bin/env python3
# mac_main.py — Mac development composition root
#
# This is the ONLY file that knows we are running on a Mac.
# Same Brain, same interfaces — different hardware injected.
#
# Peripheral wiring:
#   Audio source → MacMicSource (sounddevice, built-in or USB mic)
#                  or SerialAudioSource (drone-pico connected via USB)
#   TTS          → MacTTS (macOS `say`)
#   LLM          → OllamaLLM → NullLLM (cascade)
#   Memory       → MaxMemory (SQLite, local)
#   Events       → CompositeEventBus([CursesEventBus, PrintEventBus])
#
# Usage:
#   python mac_main.py [--config config.json] [--serial /dev/tty.usbmodem...]
#   python mac_main.py --serial /dev/tty.usbmodem0001   # drone-pico mic
#   python mac_main.py                                   # built-in Mac mic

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
    parser = argparse.ArgumentParser(description="Max brain (Mac dev mode)")
    parser.add_argument("--config", default="config.json")
    parser.add_argument(
        "--serial",
        default=None,
        metavar="PORT",
        help="Serial port for drone-pico mic (e.g. /dev/tty.usbmodem0001). "
             "If omitted, uses Mac built-in mic via sounddevice.",
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"[mac_main] config not found: {config_path}")
        sys.exit(1)

    config = load_config(str(config_path))
    os.chdir(Path(__file__).parent)

    # ── Memory ────────────────────────────────────────────────────────────────
    from memory.db import MaxMemory
    memory = MaxMemory(config["memory"]["db_path"])

    # ── Audio source ──────────────────────────────────────────────────────────
    if args.serial:
        from impl.audio.serial_source import SerialAudioSource
        source = SerialAudioSource(port=args.serial)
        print(f"[mac_main] audio source: drone-pico via {args.serial}")
    else:
        from impl.audio.mic_source import MacMicSource
        source = MacMicSource()
        print("[mac_main] audio source: Mac built-in mic")

    # ── TTS — macOS `say` ─────────────────────────────────────────────────────
    from impl.tts.mac_tts import MacTTS
    tts = MacTTS()

    # ── LLM — Ollama → NullLLM ────────────────────────────────────────────────
    from impl.llm.ollama import get_llm
    llm_cfg = config.get("llm", {})
    llm = get_llm(
        model=llm_cfg.get("model", "llama3.2"),
        host=llm_cfg.get("host", "http://localhost:11434"),
    )

    # ── Events — Curses UI + Print (composite) ────────────────────────────────
    from impl.events.curses_bus    import CursesEventBus
    from impl.events.print_bus     import PrintEventBus
    from impl.events.composite_bus import CompositeEventBus

    events = CompositeEventBus([CursesEventBus(), PrintEventBus()])

    # ── Gate — action permission layer ──────────────────────────────────────
    from core.gate import Gate
    gate = Gate(memory=memory, events=events)

    # ── Brain ─────────────────────────────────────────────────────────────────
    from core.brain import Brain
    brain = Brain(
        source = source,
        llm    = llm,
        tts    = tts,
        memory = memory,
        events = events,
        config = config,
        gate   = gate,
    )

    print("[mac_main] Max brain starting (Mac dev mode)")
    await brain.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[mac_main] shutting down")
