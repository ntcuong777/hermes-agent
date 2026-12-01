"""A title the store refuses answers with its own words (4022), not -32603 "internal error"."""
from types import SimpleNamespace

import pytest

from gateway.session_authority import LiveSession, SessionAuthority
from gateway.session_controls import AuthorityConnection
from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_read import session_row
from tests.fixtures.storage_seed import seed_session
from tests.gateway.fixtures.storage_handles import storage_handle


@pytest.mark.asyncio
async def test_an_over_long_rename_is_a_clear_refusal(tmp_path):
    with open_persistence(profile_scope(home=tmp_path)) as db:
        seed_session(db, 's', 'test')
        epoch = db.runtime.begin_epoch(instance_id='current')
        authority = SessionAuthority(SimpleNamespace(_draining=False), profile_id='owned', instance_id='current',
                                     epoch=epoch, persistence=storage_handle(tmp_path))
        authority.sessions['s'] = LiveSession(None, 'route')
        owner = AuthorityConnection(authority, object(), {'user_id': 'owner'})
        try:
            def rename(request_id, title):
                return owner.dispatch({'id': 1, 'method': 'session.mutate', 'params': {
                    'session_id': 's', 'request_id': request_id, 'expected_revision': session_row(db, 's')['runtime_revision'],
                    'operation': 'rename', 'payload': {'title': title}}})
            refused = await rename('r1', 'x' * 112)
            assert refused['error']['code'] == 4022, refused
            assert refused['error']['message'] == 'Title too long (112 chars, max 100)', refused
            assert refused['error']['data']['reason'] == 'invalid_params'
            assert refused['error']['data']['field'] == 'title'
            ok = await rename('r2', 'y' * 100)
            assert ok['result']['title'] == 'y' * 100, ok
        finally:
            await owner.close()
