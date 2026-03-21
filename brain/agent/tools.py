# agent/tools.py — MCP tool stubs
#
# These are the function signatures and contracts for Max's physical capabilities.
# All return {"error": "not_implemented"} until the peripheral is built and
# connected.
#
# Implementation map:
#   detect_presence()         → Presence Sense (Nexmon WiFi CSI on Pi 4)
#   air_scout_*()             → Air Scout (SpeedyBee F405 drone, MAVLink)
#   ground_scout_*()          → Ground Scout (rover Pico + mx-motor, steering servo)
#   glove_*()                 → Glove (MPU6050, MicroPython, MQTT)
#   memory_*()                → MaxMemory (SQLite, already implemented)
#
# When a peripheral comes online, replace the stub body with the real call.
# The function signature (name, args, return shape) is the contract — don't
# change it without updating the LLM tool definition.


_NOT_IMPL = {"error": "not_implemented"}


# ── Presence Sense ────────────────────────────────────────────────────────────

def detect_presence() -> dict:
    """
    Detect whether any person is present in the room using WiFi CSI
    (Channel State Information) via Nexmon on the Pi 4.

    Returns:
        {"present": bool, "confidence": float}
    """
    return _NOT_IMPL


# ── Air Scout ────────────────────────────────────────────────────────────────

def air_scout_take_off(altitude_m: float = 1.0) -> dict:
    """
    Launch the Air Scout drone to the specified altitude.

    Args:
        altitude_m: Target hover altitude in metres (0.5–3.0)

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


def air_scout_land() -> dict:
    """
    Land the Air Scout drone immediately.

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


def air_scout_scan_room() -> dict:
    """
    Fly a slow arc pattern around the room and capture a 360° scan.
    Uses the onboard camera + optional distance sensors.

    Returns:
        {"map": dict, "image_path": str} or {"error": str}
    """
    return _NOT_IMPL


def air_scout_go_to(x: float, y: float, z: float) -> dict:
    """
    Move the Air Scout to the specified coordinates relative to home.

    Args:
        x, y: Horizontal position in metres
        z:    Altitude in metres

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


def air_scout_return_home() -> dict:
    """
    Return the Air Scout to its launch position and land.

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


# ── Ground Scout ──────────────────────────────────────────────────────────────

def ground_scout_go_to(x: float, y: float) -> dict:
    """
    Drive the Ground Scout rover to the specified floor coordinates.

    Args:
        x, y: Position in metres relative to home (forward=+x, left=+y)

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


def ground_scout_stop() -> dict:
    """
    Emergency stop the Ground Scout immediately.

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


def ground_scout_return_home() -> dict:
    """
    Drive the Ground Scout back to its home position.

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


# ── Glove ─────────────────────────────────────────────────────────────────────

def glove_get_orientation() -> dict:
    """
    Read the current orientation of the Glove peripheral (MPU6050 IMU).

    Returns:
        {"roll": float, "pitch": float, "yaw": float}   (degrees)
        or {"error": str}
    """
    return _NOT_IMPL


def glove_get_gesture() -> dict:
    """
    Return the last detected gesture from the Glove.

    Returns:
        {"gesture": str, "confidence": float}
        Gesture names: "open", "fist", "point", "swipe_left", "swipe_right"
    """
    return _NOT_IMPL


def glove_vibrate(pattern: str = "short") -> dict:
    """
    Trigger haptic feedback on the Glove.

    Args:
        pattern: "short" | "long" | "double"

    Returns:
        {"status": "ok"} or {"error": str}
    """
    return _NOT_IMPL


# ── Memory (implemented — delegates to MaxMemory) ────────────────────────────

def memory_set_fact(key: str, value: str, memory) -> dict:
    """
    Store a persistent fact in Max's SQLite memory.

    Args:
        key:    Fact identifier (e.g. "owner_name")
        value:  Fact value (e.g. "Andy")
        memory: MaxMemory instance (injected by pipeline)

    Returns:
        {"status": "ok"}
    """
    memory.set_fact(key, value)
    return {"status": "ok"}


def memory_get_facts(memory) -> dict:
    """
    Retrieve all stored facts from Max's memory.

    Args:
        memory: MaxMemory instance (injected by pipeline)

    Returns:
        {"facts": dict[str, str]}
    """
    return {"facts": memory.get_facts()}


def memory_get_history(limit: int = 20, memory = None) -> dict:
    """
    Return recent conversation history.

    Args:
        limit:  Max number of turns to return
        memory: MaxMemory instance (injected by pipeline)

    Returns:
        {"history": list[dict]}
    """
    if memory is None:
        return {"error": "no_memory"}
    return {"history": memory.get_history(limit)}
