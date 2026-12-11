"""``suggested`` in the session's pending controls (the ``approval.request`` event the TUI and the desktop read
through the shared authority) and across the hosted managed worker (case table rows 1 to 3)."""

from types import SimpleNamespace

import pytest

from gateway.session_events import SessionEvents
from gateway.session_pending_controls import PendingControls

SID = "owned-session"
KEY = "agent:main:local:dm:suggested"


class Recorder(SessionEvents):
    def __init__(self):
        super().__init__()
        self.published = []

    def publish(self, session_id, payload, event_type=None, **kw):
        self.published.append((event_type, dict(payload)))
        return True


def _register(**data) -> dict:
    controls = PendingControls(Recorder())
    controls.register(SID, KEY, 1, {"request_id": "r1", "command": "ls", "description": "d", **data})
    (event, prompt), = controls.events.published
    assert event == "approval.request"
    return prompt


def test_absent_changes_nothing():
    prompt = _register()
    assert "suggested" not in prompt and prompt["choices"] == ["once", "deny", "session", "always"]


@pytest.mark.parametrize("value", ["once", "session", "always"])
def test_offered_suggestion_rides_in_the_prompt_and_choices_do_not_move(value):
    prompt = _register(suggested=value)
    assert prompt["suggested"] == value
    assert prompt["choices"] == _register()["choices"]


@pytest.mark.parametrize("value", ["deny", "bogus", None, 0, ["once"]])
def test_suggested_deny_or_unknown_dropped(value):
    assert "suggested" not in _register(suggested=value)


@pytest.mark.parametrize("flags", [{"smart_denied": True}, {"allow_session": False, "allow_permanent": False}])
def test_dropped_when_not_in_choices(flags):
    assert "suggested" not in _register(suggested="always", **flags)
    assert "suggested" not in _register(suggested="session", **flags)
    assert _register(suggested="once", **flags)["suggested"] == "once"


def test_dropped_on_a_deny_only_mcp_card_and_on_an_edit_card():
    mcp = {"server": "s", "tool": "t", "arguments_cut": True}
    assert _register(mcp=mcp, suggested="once")["choices"] == ["deny"]
    assert "suggested" not in _register(mcp=mcp, suggested="once")
    edit = _register(edit={"path": "p"}, suggested="always")
    assert edit["choices"] == ["once", "deny"] and "suggested" not in edit


# -- hosted managed worker: it forwards a fixed field set, so the suggestion is dropped there -----------------

class _Channel:
    def __init__(self):
        self.sent = []

    def send(self, kind, **fields):
        self.sent.append((kind, fields))


def test_managed_worker_drops_it(monkeypatch):
    """Harmless: the worker's frame has no ``suggested``, the owner accepts that frame, and the card it
    registers is the one it was before the field existed."""
    import agent.managed_worker as mw
    from gateway.session_managed_worker import _prompt_frame

    monkeypatch.setattr("approval.gate.ack_gateway_approval", lambda route, request_id: None)
    channel = _Channel()
    worker = object.__new__(mw.WorkerControls)
    worker.channel, worker.route = channel, "r"
    worker.approval({"request_id": "r1", "command": "ls", "description": "d", "allow_session": True,
                     "allow_permanent": True, "smart_denied": False, "suggested": "always", "pattern_key": "k"})
    (kind, fields), = channel.sent
    assert kind == "approval" and "suggested" not in fields["data"]

    controls = PendingControls(Recorder())
    authority = SimpleNamespace(
        sessions={SID: SimpleNamespace(controls=controls, route=KEY, event_stream=controls.events)},
        register_approval=lambda sid, generation, route, data: controls.register(sid, route, generation, data))
    ref = SimpleNamespace(session_id=SID)
    handled = _prompt_frame(authority, ref, {"generation": 1}, SimpleNamespace(respond=lambda *a: None),
                            {"type": "approval", "data": fields["data"]})
    assert handled is True
    (_, prompt), = controls.events.published
    assert "suggested" not in prompt and prompt["choices"] == ["once", "deny", "session", "always"]


@pytest.mark.asyncio
async def test_approval_replay_read_carries_suggested_only_when_the_prompt_has_one(tmp_path):
    """The Desktop's ``approval.pending`` replay restores the highlight; without one the reply is as it was."""
    from gateway.session_authority import LiveSession, SessionAuthority
    from gateway.session_controls import AuthorityConnection
    from tests.fixtures.storage_seed import seed_session
    from tests.gateway.fixtures.storage_handles import storage_handle

    with storage_handle(tmp_path) as db:
        seed_session(db, 's', 'test')
        epoch = db.runtime.begin_epoch(instance_id='current')
        authority = SessionAuthority(SimpleNamespace(_draining=False), profile_id='owned',
                                     instance_id='current', persistence=db, epoch=epoch)
        live = authority.sessions['s'] = LiveSession(None, 'route')
        base = {'kind': 'approval', 'execution_generation': 1, 'command': 'x', 'description': 'd',
                'choices': ['once', 'deny', 'session', 'always']}
        live.controls.pending['p1'] = ('route', {**base, 'prompt_id': 'p1', 'suggested': 'always'})
        live.controls.pending['p2'] = ('route', {**base, 'prompt_id': 'p2'})
        viewer = AuthorityConnection(authority, object(), {'user_id': 'owner'})
        try:
            reply = await viewer.dispatch({'id': 1, 'method': 'approval.pending', 'params': {'session_id': 's'}})
            rows = {row['request_id']: row for row in reply['result']['approvals']}
            assert rows['p1']['suggested'] == 'always' and 'suggested' not in rows['p2']
        finally:
            await viewer.close()
