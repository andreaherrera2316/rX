# mic_tcp.py — receive audio from the relay server instead of USB serial
#
# Drop-in replacement for the serial reader in MicMonitor.
# Connect to relay port 5001 (brain side), receive 8-bit audio from Pico.
#
# Audio format (from max-node-pico firmware):
#   Raw 8-bit PCM, 8kHz, mono, unsigned (128 = silence)
#   Converted here to 12-bit range (0–4095, 2048 = silence) to match
#   the rest of the pipeline which expects the same scale as the ADC.
#
# Usage in MicMonitor:
#   Replace the _reader thread with start_tcp_reader()
#   Everything else (VAD, Whisper, Max) stays the same.

import socket
import struct
import threading
import time
import math

RELAY_HOST = "168.231.113.54"
RELAY_PORT = 5001           # brain side of the relay
CHUNK      = 4096           # bytes per recv() call
RECONNECT_DELAY = 3.0       # seconds between reconnect attempts


def _8bit_to_12bit(byte_val: int) -> int:
    """Convert 8-bit unsigned sample (0-255, 128=silence)
       to 12-bit range (0-4095, 2048=silence) matching ADC output."""
    # Shift: 128 → 2048, 0 → 0, 255 → 4080
    return byte_val << 4


class TcpMicReader:
    """
    Connects to the relay and feeds audio into a MicMonitor instance.

    Designed to be a drop-in replacement for the USB serial _reader thread.
    Call start() to begin; it runs in a background thread.
    """

    def __init__(self, monitor, host: str = RELAY_HOST, port: int = RELAY_PORT):
        self._mon   = monitor
        self._host  = host
        self._port  = port
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self):
        """Start the background reader thread."""
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        """Main loop: connect → read → feed monitor → reconnect on drop."""
        while self._mon.running:
            try:
                self._connect_and_stream()
            except Exception as e:
                if self._mon.running:
                    print(f"[tcp-mic] error: {e}")
            if self._mon.running:
                print(f"[tcp-mic] reconnecting in {RECONNECT_DELAY}s...")
                time.sleep(RECONNECT_DELAY)

    def _connect_and_stream(self):
        print(f"[tcp-mic] connecting to {self._host}:{self._port}")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(10.0)
        sock.connect((self._host, self._port))
        sock.settimeout(None)
        self._sock = sock
        print("[tcp-mic] connected — streaming")

        buf = bytearray()
        mon = self._mon

        try:
            while mon.running:
                chunk = sock.recv(CHUNK)
                if not chunk:
                    break   # relay closed connection
                buf.extend(chunk)

                # Process each byte as one 8-bit audio sample
                for byte_val in buf:
                    sample = _8bit_to_12bit(byte_val)

                    with mon._lock:
                        mon.user_samples.append(sample)
                        mon._vad_lookback.append(sample)
                        if mon._vad_collecting:
                            mon._vad_samples.append(sample)

                # Update volume display
                with mon._lock:
                    if len(mon.user_samples) >= 64:
                        recent = list(mon.user_samples)[-64:]
                        silence = 2048
                        rms    = math.sqrt(sum((s - silence)**2 for s in recent) / 64)
                        gated  = max(0.0, rms - 80)
                        mon.user_vol_pct = min(100.0, gated / (silence / 2) * 100)

                buf.clear()

        finally:
            sock.close()
            self._sock = None
            print("[tcp-mic] disconnected")
