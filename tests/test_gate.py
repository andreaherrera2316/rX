# tests/test_gate.py — action gatekeeper tests
#
# Tests the role hierarchy, fail-closed behavior, memory resolution,
# and audit event emission.

import pytest
from conftest import MockEventBus, MockMemory
from core.gate import Gate, ACTION_REGISTRY
from interfaces.gate import Identity, GateResult, ActionAllowed, ActionDenied


@pytest.fixture
def gate_env():
    """Returns (gate, memory, events) for a fully wired test gate."""
    memory = MockMemory()
    events = MockEventBus()
    gate = Gate(memory=memory, events=events)
    return gate, memory, events


def _id(name=None, role="anonymous", source="voice", pid="ear_01"):
    return Identity(name=name, role=role, source=source, pid=pid)


# ── Role hierarchy ─────────────────────────────────────────────────────────

def test_owner_can_do_everything(gate_env):
    gate, _, _ = gate_env
    owner = _id(name="Andy", role="owner")
    for action in ACTION_REGISTRY:
        result = gate.check(action, owner)
        assert result.allowed, f"owner denied {action}"


def test_anonymous_allowed_anyone_actions(gate_env):
    gate, _, _ = gate_env
    anon = _id()
    for action, min_role in ACTION_REGISTRY.items():
        if min_role == "anyone":
            result = gate.check(action, anon)
            assert result.allowed, f"anonymous denied {action} (requires anyone)"


def test_anonymous_denied_trusted_actions(gate_env):
    gate, _, _ = gate_env
    anon = _id()
    result = gate.check("api.speak", anon)
    assert not result.allowed
    assert "trusted" in result.reason


def test_guest_allowed_guest_actions(gate_env):
    gate, _, _ = gate_env
    guest = _id(name="Student", role="guest")
    result = gate.check("tool.memory.get_facts", guest)
    assert result.allowed


def test_guest_denied_trusted_actions(gate_env):
    gate, _, _ = gate_env
    guest = _id(name="Student", role="guest")
    result = gate.check("api.speak", guest)
    assert not result.allowed


def test_trusted_allowed_trusted_actions(gate_env):
    gate, _, _ = gate_env
    trusted = _id(name="Andrea", role="trusted")
    result = gate.check("api.speak", trusted)
    assert result.allowed


def test_trusted_denied_owner_actions(gate_env):
    gate, _, _ = gate_env
    trusted = _id(name="Andrea", role="trusted")
    result = gate.check("admin.set_role", trusted)
    assert not result.allowed


# ── Fail-closed ────────────────────────────────────────────────────────────

def test_unknown_action_requires_owner(gate_env):
    gate, _, _ = gate_env
    # Unknown action → defaults to "owner"
    guest = _id(name="Student", role="guest")
    result = gate.check("car.unlock", guest)
    assert not result.allowed

    owner = _id(name="Andy", role="owner")
    result = gate.check("car.unlock", owner)
    assert result.allowed


# ── Memory resolution ──────────────────────────────────────────────────────

def test_role_resolved_from_memory(gate_env):
    gate, memory, _ = gate_env
    memory.enroll_speaker("Andy")
    memory.set_role("Andy", "owner")

    # Identity says "anonymous" but has a name — gate resolves from memory
    identity = _id(name="Andy", role="anonymous", source="voice")
    result = gate.check("admin.set_role", identity)
    assert result.allowed
    assert result.identity.role == "owner"


def test_unresolved_name_stays_guest(gate_env):
    gate, memory, _ = gate_env
    memory.enroll_speaker("NewPerson")
    # NewPerson is enrolled but never got set_role → defaults to "guest"

    identity = _id(name="NewPerson", role="anonymous", source="voice")
    result = gate.check("api.speak", identity)
    assert not result.allowed
    assert result.identity.role == "guest"


# ── Audit events ───────────────────────────────────────────────────────────

def test_allowed_emits_action_allowed(gate_env):
    gate, _, events = gate_env
    gate.check("api.health", _id())
    allowed = events.of_type(ActionAllowed)
    assert len(allowed) == 1
    assert allowed[0].action == "api.health"


def test_denied_emits_action_denied(gate_env):
    gate, _, events = gate_env
    gate.check("admin.set_role", _id(name="Student", role="guest"))
    denied = events.of_type(ActionDenied)
    assert len(denied) == 1
    assert denied[0].action == "admin.set_role"
    assert denied[0].required == "owner"
    assert "owner" in denied[0].reason
