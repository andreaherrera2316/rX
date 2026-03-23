# interfaces/gate.py — action gatekeeper interface
#
# Every action Max can perform goes through the gate.
# The gate checks: does this identity have permission for this action?
#
# Identity is resolved differently per control surface:
#   voice pipeline  → speaker name from voice match
#   REST API        → API token from header
#   MQTT            → device ID from payload
#   WebSocket text  → anonymous (no identity yet)

from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Identity:
    """Who is requesting the action."""
    name:   str | None          # speaker name, or None if anonymous
    role:   str                 # "owner" | "trusted" | "guest" | "anonymous"
    source: str                 # "voice" | "api_token" | "device" | "unknown"
    pid:    str = ""            # peripheral/device ID


@dataclass
class GateResult:
    """Outcome of a permission check."""
    allowed:  bool
    action:   str
    identity: Identity
    reason:   str = ""


# Audit events — emitted by the gate on every check
@dataclass
class ActionAllowed:
    action:   str
    identity: Identity


@dataclass
class ActionDenied:
    action:   str
    identity: Identity
    required: str               # minimum role needed
    reason:   str


class IGate(ABC):
    @abstractmethod
    def check(self, action: str, identity: Identity) -> GateResult:
        """Check whether identity may perform action. Never raises."""
        ...
