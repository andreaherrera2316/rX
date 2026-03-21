#!/usr/bin/env python3
"""
host/ping_test.py — headless end-to-end test for the Max brain.

1. Opens /ws/events  → listens for response events
2. Opens /ws/audio   → sends text message "hello max"
3. Waits up to 60s for a complete reply
4. Prints a pass/fail summary

Usage: .venv/bin/python host/ping_test.py [--host 192.168.4.1]
"""

import argparse
import json
import sys
import threading
import time
import websocket

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="192.168.4.1")
    parser.add_argument("--ws-port", type=int, default=8080)
    parser.add_argument("--timeout", type=int, default=90,
                        help="Seconds to wait for a complete reply")
    args = parser.parse_args()

    events_url = f"ws://{args.host}:{args.ws_port}/ws/events"
    audio_url  = f"ws://{args.host}:{args.ws_port}/ws/audio"

    # ── Shared result ─────────────────────────────────────────────────────────
    result = {
        "connected_events": False,
        "connected_audio":  False,
        "transcription":    None,
        "reply_started":    False,
        "reply_tokens":     [],
        "reply_complete":   False,
        "tts_speaking":     False,
        "tts_done":         False,
        "states_seen":      [],
        "error":            None,
    }
    done = threading.Event()

    # ── Events WebSocket ──────────────────────────────────────────────────────
    def on_event_message(ws, message):
        try:
            evt = json.loads(message)
        except Exception:
            print(f"  [events] non-JSON: {message[:80]}")
            return
        etype = evt.get("type", "unknown")
        ts = time.strftime("%H:%M:%S")
        # Print every event so we can see what flows
        if etype not in ("reply_token", "audio_level"):   # suppress spammy ones
            print(f"  [{ts}] ← {etype}  {str(evt)[:100]}")

        if etype == "state":
            s = evt.get("state", "")
            result["states_seen"].append(s)
            print(f"  [{ts}] state → {s}")

        elif etype == "transcription":
            result["transcription"] = evt.get("text", "")
            print(f"  [{ts}] transcription: {result['transcription']!r}")

        elif etype == "reply_started":
            result["reply_started"] = True
            print(f"  [{ts}] reply started")

        elif etype == "reply_token":
            result["reply_tokens"].append(evt.get("token", ""))

        elif etype == "reply_complete":
            result["reply_complete"] = True
            full = evt.get("text", "".join(result["reply_tokens"]))
            print(f"  [{ts}] reply complete: {full!r}")

        elif etype == "tts_speaking":
            result["tts_speaking"] = True
            print(f"  [{ts}] TTS speaking")

        elif etype == "tts_done":
            result["tts_done"] = True
            print(f"  [{ts}] TTS done  ← pipeline complete!")
            done.set()

        elif etype == "tts_interrupted":
            print(f"  [{ts}] TTS interrupted")
            done.set()

    def on_event_open(ws):
        result["connected_events"] = True
        print(f"  [events] connected to {events_url}")

    def on_event_error(ws, err):
        result["error"] = str(err)
        print(f"  [events] error: {err}")
        done.set()

    events_ws = websocket.WebSocketApp(
        events_url,
        on_open=on_event_open,
        on_message=on_event_message,
        on_error=on_event_error,
    )
    events_thread = threading.Thread(
        target=lambda: events_ws.run_forever(), daemon=True)
    events_thread.start()

    # Give events WS a moment to connect
    time.sleep(1.5)
    if not result["connected_events"]:
        print(f"FAIL — could not connect to events WS at {events_url}")
        sys.exit(1)

    # ── Audio WebSocket → send text ───────────────────────────────────────────
    try:
        print(f"  [audio] connecting to {audio_url}…")
        audio_ws = websocket.create_connection(audio_url, timeout=10)
        result["connected_audio"] = True
        print("  [audio] connected")

        # Handshake
        hs = json.dumps({"id": "ping-test", "format": "pcm_16bit_16khz", "type": "phone"})
        audio_ws.send(hs)
        print("  [audio] handshake sent")

        # Text message
        msg = json.dumps({"type": "text", "text": "hello max, how are you?", "lang": "en"})
        audio_ws.send(msg)
        print("  [audio] text message sent: 'hello max, how are you?'")

    except Exception as e:
        print(f"FAIL — audio WS error: {e}")
        sys.exit(1)

    # ── Wait for reply ────────────────────────────────────────────────────────
    print(f"\n  waiting up to {args.timeout}s for complete reply…\n")
    done.wait(timeout=args.timeout)

    # Clean up
    try: audio_ws.close()
    except: pass
    events_ws.close()

    # ── Results ───────────────────────────────────────────────────────────────
    print("\n" + "═" * 56)
    print("  RESULTS")
    print("═" * 56)
    ok = []
    fail = []

    def check(label, value):
        if value:
            ok.append(f"  ✓  {label}")
        else:
            fail.append(f"  ✗  {label}")

    check("events WS connected",         result["connected_events"])
    check("audio WS connected",          result["connected_audio"])
    check("reply_started event received", result["reply_started"])
    check("reply_complete event received", result["reply_complete"])
    check("TTS speaking event received",  result["tts_speaking"])
    check("TTS done event received",      result["tts_done"])

    reply_text = "".join(result["reply_tokens"]) or "(none)"
    states     = " → ".join(result["states_seen"]) or "(none)"

    for line in ok:   print(line)
    for line in fail: print(line)
    print(f"\n  States seen:  {states}")
    print(f"  Reply tokens: {reply_text[:120]}")
    if result["error"]:
        print(f"  Error: {result['error']}")

    print("═" * 56)
    if fail:
        print("  OVERALL: FAIL")
        sys.exit(1)
    else:
        print("  OVERALL: PASS")

if __name__ == "__main__":
    main()
