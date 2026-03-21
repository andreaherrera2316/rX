# impl/audio/tcp_source.py — TCP audio source (Pi 4 production)
#
# Ear peripherals connect here over WiFi.
# Protocol: JSON handshake line → raw PCM stream.

from __future__ import annotations

import asyncio
import json
from typing import Callable

from interfaces.audio_source import IAudioSource

SUPPORTED_FORMATS = frozenset({"pcm_8bit_8khz", "pcm_16bit_8khz", "pcm_16bit_16khz"})


class TCPAudioSource(IAudioSource):
    """Accepts Ear connections over TCP. Each client gets its own reader task."""

    def __init__(self, host: str = "0.0.0.0", port: int = 5001):
        self._host = host
        self._port = port
        self._server: asyncio.Server | None = None

        self._on_chunk:      Callable | None = None
        self._on_connect:    Callable | None = None
        self._on_disconnect: Callable | None = None

    async def start(self, on_chunk, on_connect, on_disconnect) -> None:
        self._on_chunk      = on_chunk
        self._on_connect    = on_connect
        self._on_disconnect = on_disconnect

        self._server = await asyncio.start_server(
            self._handle, self._host, self._port)
        addrs = ", ".join(str(s.getsockname()) for s in self._server.sockets)
        print(f"[tcp] listening on {addrs}")
        async with self._server:
            await self._server.serve_forever()

    def stop(self) -> None:
        if self._server:
            self._server.close()

    async def _handle(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        addr = writer.get_extra_info("peername")
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=10.0)
        except asyncio.TimeoutError:
            writer.close()
            return
        try:
            hs  = json.loads(raw.decode().strip())
            pid = str(hs["id"])
            fmt = str(hs["format"])
            ptype = str(hs.get("type", "ear"))
        except Exception as e:
            print(f"[tcp] bad handshake from {addr}: {e}")
            writer.close()
            return

        if fmt not in SUPPORTED_FORMATS:
            print(f"[tcp] unsupported format '{fmt}' from {addr}")
            writer.close()
            return

        self._on_connect(pid, ptype, fmt)
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                self._on_chunk(pid, data, fmt)
        except Exception as e:
            print(f"[tcp] {pid} read error: {e}")
        finally:
            self._on_disconnect(pid)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
