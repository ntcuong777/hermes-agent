from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_fork_viewer_compress_is_refused_when_no_plugin_answers(tmp_path, monkeypatch):
    """fork: fail closed. With no lane plugin the chat may be lane-owned, so the compress never starts."""
    from gateway import session_lane_seam as seam

    async def no_opinion(kind, **_ctx):
        return None

    monkeypatch.setattr(seam, 'route', no_opinion)
    with pytest.raises(Exception) as refused:
        await seam.mutation_guard(
            SimpleNamespace(), None, SimpleNamespace(session_id='s'), {'operation': 'compress'})
    assert getattr(refused.value, 'reason', None) == 'permission_denied'
