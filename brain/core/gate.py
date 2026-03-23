# core/gate.py — action gatekeeper
#
# Single checkpoint between every external input and every action Max performs.
# Fail-closed: unknown actions require owner.
#
# To add a new action, add one line to ACTION_REGISTRY.
# To audit what's been allowed/denied, watch ActionAllowed/ActionDenied events.

from __future__ import annotations

from interfaces.gate import (IGate, Identity, GateResult,
                              ActionAllowed, ActionDenied)
from interfaces.event_bus import IEventBus
from interfaces.memory    import IMemory


# Role hierarchy: higher number = more privilege
ROLE_LEVEL = {
    "anonymous": 0,
    "anyone":    0,     # alias used in registry
    "guest":     1,
    "trusted":   2,
    "owner":     3,
}

# ── Action registry ────────────────────────────────────────────────────────
# Every capability Max has. Value = minimum role required.
# Unknown actions default to "owner" (fail-closed).

ACTION_REGISTRY: dict[str, str] = {
    # Voice pipeline
    "voice.listen":             "anyone",       # passive — Max just hears
    "voice.respond":            "anyone",       # Max can respond to anyone

    # Text input (WebSocket typed text)
    "text.chat":                "anyone",       # typed text to LLM

    # REST API
    "api.health":               "anyone",       # harmless status check
    "api.chat":                 "anyone",       # LLM chat
    "api.speak":                "trusted",      # controls Max's speaker
    "api.enroll":               "trusted",      # modifies voice profiles
    "api.voice":                "anyone",       # workshop challenge endpoint
    "api.profiles":             "anyone",       # list enrolled profiles

    # MQTT
    "mqtt.speak":               "trusted",      # remote TTS command

    # Admin
    "admin.set_role":           "owner",        # promote/demote people
    "admin.forget_speaker":     "owner",        # destructive — removes profile
    "admin.config":             "owner",        # any config change

    # Agent tools — memory
    "tool.memory.set_fact":     "owner",        # modifies persistent memory
    "tool.memory.get_facts":    "guest",        # read-only

    # Agent tools — physical actuators (future)
    "motor.drive":              "owner",
    "motor.stop":               "trusted",      # safety stop
    "rover.goto":               "owner",
    "rover.stop":               "trusted",
    "rover.home":               "trusted",
    "drone.takeoff":            "owner",
    "drone.land":               "trusted",      # safety action
    "drone.goto":               "owner",
    "drone.home":               "trusted",
}


class Gate(IGate):
    """
    Action gatekeeper. Checks role hierarchy against action registry.

    Thread-safe: Gate is stateless — reads from memory (already thread-safe)
    and emits events to the bus (already thread-safe).
    """

    def __init__(self, memory: IMemory, events: IEventBus):
        self._memory = memory
        self._events = events

    def check(self, action: str, identity: Identity) -> GateResult:
        # Resolve role from memory if we have a name but no resolved role
        resolved = self._resolve(identity)

        # Look up minimum role for this action (unknown → owner)
        min_role = ACTION_REGISTRY.get(action, "owner")

        # Compare levels
        actual  = ROLE_LEVEL.get(resolved.role, 0)
        required = ROLE_LEVEL.get(min_role, 3)
        allowed = actual >= required

        result = GateResult(
            allowed=allowed,
            action=action,
            identity=resolved,
            reason="" if allowed else f"requires {min_role}, have {resolved.role}",
        )

        # Audit trail
        if allowed:
            self._events.emit(ActionAllowed(action=action, identity=resolved))
        else:
            self._events.emit(ActionDenied(
                action=action, identity=resolved,
                required=min_role, reason=result.reason,
            ))
            print(f"[gate] DENIED {action} for "
                  f"{resolved.name or 'anonymous'} ({resolved.role})")

        return result

    def _resolve(self, identity: Identity) -> Identity:
        """If identity has a name but role is 'anonymous', look up from memory."""
        if identity.name and identity.role == "anonymous":
            role = self._memory.get_role(identity.name)
            return Identity(
                name=identity.name,
                role=role,
                source=identity.source,
                pid=identity.pid,
            )
        return identity
