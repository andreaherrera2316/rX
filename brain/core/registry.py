# core/registry.py — peripheral registry (internal Brain detail)
from __future__ import annotations
import threading
from dataclasses import dataclass


@dataclass
class PeripheralInfo:
    pid:   str
    ptype: str
    fmt:   str


class PeripheralRegistry:
    """Tracks currently connected peripherals. Thread-safe."""

    def __init__(self):
        self._lock = threading.Lock()
        self._peripherals: dict[str, PeripheralInfo] = {}

    def register(self, pid: str, ptype: str, fmt: str) -> None:
        with self._lock:
            self._peripherals[pid] = PeripheralInfo(pid=pid, ptype=ptype, fmt=fmt)

    def unregister(self, pid: str) -> None:
        with self._lock:
            self._peripherals.pop(pid, None)

    def get(self, pid: str) -> PeripheralInfo | None:
        with self._lock:
            return self._peripherals.get(pid)

    def of_type(self, ptype: str) -> list[PeripheralInfo]:
        with self._lock:
            return [p for p in self._peripherals.values() if p.ptype == ptype]

    def all(self) -> list[PeripheralInfo]:
        with self._lock:
            return list(self._peripherals.values())

    def summary(self) -> str:
        infos = self.all()
        if not infos:
            return "no peripherals"
        return ", ".join(f"{p.pid}({p.ptype})" for p in infos)
