"""Footprint of the ``extensions`` seam: the line a merge could drop without any other test noticing.

The seam is one field line on ``SessionInventoryFields`` (``tui_gateway/contracts/canonical.py``) plus the container
module. A plugin writes into it through the ``complete_info`` / ``attach_info`` kinds of ``gateway/session_lane_seam.py``.
If a merge drops the field, the plugin's facts fall back to the closed model's "Extra inputs are not permitted" log
line (strict mode: a raise), and nothing else here fails. ``hermes/scripts/upstream_gate/gate.py`` lists this file in
``FOOTPRINT_TESTS``, so ``upstream-gate`` fails on the loss.
"""

import re
from pathlib import Path

import pytest

from gateway import session_lane_seam as seam
from tui_gateway.contracts import registry
from tui_gateway.contracts.canonical import CanonicalSessionInfo, SessionInventoryFields
from tui_gateway.contracts.canonical_sessions import CanonicalSnapshotInfo

REPO = Path(__file__).resolve().parents[3]
PROTOCOL = "hermes-gateway-v1"


# The smallest valid payload of each model that carries the field.
_MINIMAL = {
    SessionInventoryFields: {},
    CanonicalSnapshotInfo: {"desktop_protocol": PROTOCOL},
    CanonicalSessionInfo: {"source": "tui", "lazy": False, "profile_id": "p", "desktop_protocol": PROTOCOL,
                           "profile_name": "n"},
}


@pytest.mark.parametrize("model", list(_MINIMAL))
def test_extensions_is_declared_and_accepts_a_bounded_plugin_fact(model):
    assert "extensions" in model.model_fields
    parsed = model.model_validate({**_MINIMAL[model], "extensions": {"lane-mirror": {"asking_off": False}}})
    assert parsed.extensions == {"lane-mirror": {"asking_off": False}}


def test_the_generated_typescript_shows_the_area():
    ts = (REPO / "apps/shared/src/gateway-contract.generated.ts").read_text(encoding="utf-8")
    snapshot = re.search(r"export interface CanonicalSnapshotInfo \{.*?\n\}", ts, re.DOTALL).group(0)
    assert "extensions?: Record<string, Record<string, unknown>> | null" in snapshot


def test_a_plugin_filling_info_through_complete_info_passes_a_strict_reply(monkeypatch):
    """A fake ``route_lane_operation`` callback does what a plugin does; the dispatcher and the contract agree."""
    from hermes_cli import plugins

    def plugin(hook, **ctx):
        ctx["info"].setdefault("extensions", {})["lane-mirror"] = {"asking_off": True}
        return [None]

    monkeypatch.setattr(plugins, "has_hook", lambda name: True)
    monkeypatch.setattr(plugins, "invoke_hook", plugin)
    monkeypatch.setattr(registry, "STRICT", True)

    info = {"desktop_protocol": PROTOCOL}
    seam.complete_info(object(), object(), info, "s1", object())
    assert info == {"desktop_protocol": PROTOCOL, "extensions": {"lane-mirror": {"asking_off": True}}}

    reply = {
        "session_id": "s1", "stored_session_id": "s1", "messages": [], "message_count": 0, "running": False,
        "authority_epoch": 1, "replay_epoch": "e1", "last_sequence": 0, "subscription_id": "sub", "revision": 1,
        "execution_generation": 1, "pending": [], "prompts": [], "info": info,
    }
    registry.check_result(registry.CANONICAL_METHODS["session.resume"], reply)
