"""The editor's model list names the account that pays, and a pick can name another one.

A plugin answers ``list_provider_accounts``; here a small stand-in keeps the pins the way an account plugin does:
one per session, set and cleared by its own slash command."""
import json
from pathlib import Path
from unittest.mock import patch

import acp
import pytest

from acp_adapter.account_choices import session_pin_ids
from acp_adapter.gateway_server import GatewayACPAgent
from acp_adapter.gateway_session_meta import model_state
from hermes_cli.gateway_client import GatewayClientError
from tests.acp_adapter.test_gateway_sessions import editor
from tests.gateway.fixtures.local_recovery_probe import child_env, daemon as gateway_process

CODEX = 'openai-codex'
CLAUDE = 'claude-subscription-directsdk'
CURRENT = {'model': 'gpt-6-codex', 'provider': CODEX}


class Accounts:
    """``labels[provider][key]``; ``pins[(session, provider)]``; the first key is the default."""

    def __init__(self, labels):
        self.labels, self.pins, self.signed_out = labels, {}, set()
        self.asked, self.commands, self.refuse_pin = [], [], False

    def rows(self, provider='', session_ids=(), model='', **_):
        self.asked.append(tuple(session_ids))
        keys = list(self.labels.get(provider, {}))
        pinned = next((self.pins[(sid, provider)] for sid in session_ids if (sid, provider) in self.pins), None)
        current = pinned or (keys[0] if keys else None)
        return [{'key': key, 'label': self.labels[provider][key], 'current': key == current, 'pinned': key == pinned,
                 'signed_out': key in self.signed_out, 'pin': f'/pin {provider} {key}',
                 'restore': f"/pin {provider} {pinned or 'default'}"} for key in keys]

    def run(self, session_id, command):
        self.commands.append((session_id, command))
        _, provider, key = command.split()
        if key == 'default':
            self.pins.pop((session_id, provider), None)
            return 'unpinned'
        if self.refuse_pin:
            return 'that login folder belongs to someone else'
        self.pins[(session_id, provider)] = key
        return 'pinned'


class Owner:
    """The gateway as the adapter sees it: the plugin's command and the model mutation."""

    def __init__(self, accounts, info=CURRENT, mutate=None):
        self.accounts, self.info, self.mutations = accounts, dict(info), []
        self.mutate = mutate or (lambda payload: {'status': 'applied'})

    async def rpc(self, method, **params):
        if method == 'slash.exec':
            return {'type': 'exec', 'output': self.accounts.run(params['session_id'], params['command'])}
        if method == 'session.mutate':
            self.mutations.append((params['session_id'], params['payload']))
            result = self.mutate(params['payload'])
            if isinstance(result, Exception):
                raise result
            return result
        if method == 'session.info':
            return dict(self.info)
        return {'session_id': params.get('session_id'), 'revision': 1, 'execution_generation': 1,
                'info': dict(self.info)}


class Editor:
    def __init__(self):
        self.said = []

    async def session_update(self, session_id, update):
        content = getattr(update, 'content', None)
        self.said.append(getattr(content, 'text', ''))


@pytest.fixture
def inventory(monkeypatch):
    rows = [{'slug': CODEX, 'name': 'OpenAI Codex', 'models': ['gpt-6-codex', 'gpt-6-mini']},
            {'slug': CLAUDE, 'name': 'Claude', 'models': ['claude-opus-5-6']}]
    monkeypatch.setattr('hermes_cli.inventory.build_models_payload', lambda *a, **k: {'providers': rows})
    monkeypatch.setattr('acp_adapter.model_catalog._named_custom_provider_catalogs', list)
    return rows


def plugin(accounts, error=None):
    def invoke(name, **kwargs):
        if error:
            raise error
        return [accounts.rows(**kwargs)] if name == 'list_provider_accounts' else []
    return patch.multiple('hermes_cli.lifecycle', has_hook=lambda name: accounts is not None or error is not None,
                          invoke_hook=invoke)


def agent_for(owner, *sessions):
    agent = GatewayACPAgent()
    agent._gateway, agent._conn = owner, Editor()
    for sid in sessions:
        agent._snapshots[sid] = {'revision': 1, 'execution_generation': 1}
    return agent


async def shown(agent, session_id='s'):
    """The model picker ``session/set_config_option`` sends back: ``(current id, [(id, name)])``."""
    reply = await agent.set_config_option(config_id='other', session_id=session_id, value='x')
    picker = next(option for option in reply.config_options if option.category == 'model')
    return picker.current_value, [(choice.value, choice.name) for choice in picker.options]


TWO = {CODEX: {'personal': 'Personal', 'work': 'Work'}, CLAUDE: {'me': 'Me'}}


@pytest.mark.asyncio
@pytest.mark.parametrize('accounts, error', [(None, None), (None, RuntimeError('boom')),
                                             (Accounts({CODEX: {'work': 'Work'}}), None)],
                         ids=['no-plugin', 'plugin-raises', 'one-account'])
async def test_without_two_accounts_the_rows_stay_plain_model_then_provider(inventory, accounts, error):
    with plugin(accounts, error):
        current, rows = await shown(agent_for(Owner(accounts), 's'))
    assert current == 'openai-codex:gpt-6-codex'
    assert rows == [('openai-codex:gpt-6-codex', 'gpt-6-codex · OpenAI Codex'),
                    ('openai-codex:gpt-6-mini', 'gpt-6-mini · OpenAI Codex'),
                    (f'{CLAUDE}:claude-opus-5-6', 'claude-opus-5-6 · Claude')]


@pytest.mark.asyncio
async def test_two_codex_accounts_give_each_codex_model_two_rows_and_claude_one(inventory):
    accounts = Accounts(TWO)
    with plugin(accounts):
        current, rows = await shown(agent_for(Owner(accounts), 's'))
    assert current == 'openai-codex:gpt-6-codex@account=personal'
    assert rows == [
        ('openai-codex:gpt-6-codex@account=personal', 'gpt-6-codex · OpenAI Codex · Personal'),
        ('openai-codex:gpt-6-codex@account=work', 'gpt-6-codex · OpenAI Codex · Work'),
        ('openai-codex:gpt-6-mini@account=personal', 'gpt-6-mini · OpenAI Codex · Personal'),
        ('openai-codex:gpt-6-mini@account=work', 'gpt-6-mini · OpenAI Codex · Work'),
        (f'{CLAUDE}:claude-opus-5-6', 'claude-opus-5-6 · Claude')]


@pytest.mark.asyncio
async def test_the_account_that_pays_stands_first_and_the_current_id_names_it(inventory):
    accounts = Accounts(TWO)
    accounts.pins[('s', CODEX)] = 'work'
    with plugin(accounts):
        current, rows = await shown(agent_for(Owner(accounts), 's'))
    assert current == 'openai-codex:gpt-6-codex@account=work'
    assert [row[0] for row in rows[:2]] == [current, 'openai-codex:gpt-6-codex@account=personal']


@pytest.mark.asyncio
async def test_with_no_account_known_to_pay_the_current_row_stays_as_it_is(inventory):
    accounts = Accounts(TWO)
    accounts.rows = lambda **kw: [{**row, 'current': False} for row in Accounts.rows(accounts, **kw)]
    with plugin(accounts):
        current, rows = await shown(agent_for(Owner(accounts), 's'))
    assert current == 'openai-codex:gpt-6-codex'
    assert rows[0] == (current, 'gpt-6-codex · OpenAI Codex')


@pytest.mark.asyncio
async def test_picking_the_other_accounts_row_pins_this_session_only(inventory):
    accounts = Accounts(TWO)
    owner = Owner(accounts)
    agent = agent_for(owner, 's', 'other')
    with plugin(accounts):
        await agent.set_session_model(model_id='openai-codex:gpt-6-mini@account=work', session_id='s')
    assert accounts.pins == {('s', CODEX): 'work'}
    assert accounts.commands == [('s', f'/pin {CODEX} work')]
    assert owner.mutations == [('s', {'model': 'gpt-6-mini', 'provider': CODEX})]


def _refused(payload):
    return GatewayClientError('model_resolution_failed')


@pytest.mark.asyncio
@pytest.mark.parametrize('before', [None, 'personal'], ids=['was-unpinned', 'was-pinned'])
async def test_a_refused_pin_leaves_the_model_and_says_why(inventory, before):
    accounts = Accounts(TWO)
    accounts.refuse_pin = True
    if before:
        accounts.pins[('s', CODEX)] = before
    owner = Owner(accounts)
    agent = agent_for(owner, 's')
    with plugin(accounts), pytest.raises(acp.RequestError, match='belongs to someone else'):
        await agent.set_session_model(model_id='openai-codex:gpt-6-mini@account=work', session_id='s')
    assert owner.mutations == []
    assert accounts.pins.get(('s', CODEX)) == before
    assert 'belongs to someone else' in ''.join(agent._conn.said)


@pytest.mark.asyncio
async def test_an_account_the_plugin_does_not_list_is_refused(inventory):
    accounts = Accounts(TWO)
    owner = Owner(accounts)
    with plugin(accounts), pytest.raises(acp.RequestError, match="no usable account 'gone'"):
        await agent_for(owner, 's').set_session_model(
            model_id='openai-codex:gpt-6-mini@account=gone', session_id='s')
    assert owner.mutations == [] and accounts.commands == []


@pytest.mark.asyncio
@pytest.mark.parametrize('before', [None, 'personal'], ids=['was-unpinned', 'was-pinned'])
@pytest.mark.parametrize('mutate', [_refused, lambda payload: {'status': 'cancelled'}], ids=['refused', 'declined'])
async def test_a_model_that_does_not_apply_puts_the_pin_back(inventory, before, mutate):
    accounts = Accounts(TWO)
    if before:
        accounts.pins[('s', CODEX)] = before
    with plugin(accounts), pytest.raises(GatewayClientError):
        await agent_for(Owner(accounts, mutate=mutate), 's').set_session_model(
            model_id='openai-codex:gpt-6-mini@account=work', session_id='s')
    assert accounts.commands == [('s', f'/pin {CODEX} work'), ('s', f"/pin {CODEX} {before or 'default'}")]
    assert accounts.pins.get(('s', CODEX)) == before


@pytest.mark.asyncio
@pytest.mark.parametrize('outcome, pinned', [('refused', None), ('applied', 'work')])
async def test_a_pick_stored_for_the_next_turn_keeps_its_pin_unless_it_is_refused(inventory, outcome, pinned):
    accounts = Accounts(TWO)
    agent = agent_for(Owner(accounts, mutate=lambda payload: {'status': 'deferred', 'model': payload['model']}), 's')
    with plugin(accounts):
        await agent.set_session_model(model_id='openai-codex:gpt-6-mini@account=work', session_id='s')
        await agent._project_session_state('session.updated', 's', 's', {
            'operation': 'model', 'status': outcome, 'target_model': 'gpt-6-mini'}, {})
    assert accounts.commands[0] == ('s', f'/pin {CODEX} work')
    assert accounts.pins.get(('s', CODEX)) == pinned


@pytest.mark.asyncio
@pytest.mark.parametrize('second, pins', [('anthropic:claude-opus-5-6', {}),
                                          ('anthropic:claude-opus-5-6@account=side', {('s', 'anthropic'): 'side'})],
                         ids=['no-account', 'another-provider'])
@pytest.mark.parametrize('status', ['deferred', 'applied'])
async def test_a_stored_pick_that_another_replaces_gives_its_pin_back(inventory, second, pins, status):
    accounts = Accounts({**TWO, 'anthropic': {'main': 'Main', 'side': 'Side'}})
    answers = iter(('deferred', status))
    agent = agent_for(Owner(accounts, mutate=lambda payload: {'status': next(answers), 'model': payload['model']}), 's')
    with plugin(accounts):
        await agent.set_session_model(model_id='openai-codex:gpt-6-mini@account=work', session_id='s')
        await agent.set_session_model(model_id=second, session_id='s')
    assert accounts.pins == pins


@pytest.mark.asyncio
async def test_a_restore_that_times_out_keeps_the_note_of_the_new_pick(inventory):
    accounts = Accounts({**TWO, 'anthropic': {'main': 'Main', 'side': 'Side'}})
    agent = agent_for(Owner(accounts, mutate=lambda payload: {'status': 'deferred', 'model': payload['model']}), 's')
    run = accounts.run

    def slow_restore(session_id, command):
        if command == f'/pin {CODEX} default':
            raise TimeoutError
        return run(session_id, command)
    with plugin(accounts):
        await agent.set_session_model(model_id='openai-codex:gpt-6-mini@account=work', session_id='s')
        accounts.run = slow_restore
        with pytest.raises(TimeoutError):
            await agent.set_session_model(model_id='anthropic:claude-opus-5-6@account=side', session_id='s')
        await agent._project_session_state('session.updated', 's', 's', {
            'operation': 'model', 'status': 'refused', 'target_model': 'claude-opus-5-6'}, {})
    assert accounts.pins == {('s', CODEX): 'work'}


@pytest.mark.asyncio
async def test_an_id_saved_without_an_account_leaves_the_account_alone(inventory):
    accounts = Accounts(TWO)
    accounts.pins[('s', CODEX)] = 'work'
    owner = Owner(accounts)
    with plugin(accounts):
        await agent_for(owner, 's').set_session_model(model_id='openai-codex:gpt-6-mini', session_id='s')
    assert accounts.pins == {('s', CODEX): 'work'} and accounts.commands == []
    assert owner.mutations == [('s', {'model': 'gpt-6-mini', 'provider': CODEX})]


@pytest.mark.asyncio
@pytest.mark.parametrize('model_id, model', [('openai-codex:a@b', 'a@b'),
                                             ('openai-codex:a@b@account=work', 'a@b'),
                                             ('openai-codex:x@accounting', 'x@accounting')])
async def test_a_model_name_that_holds_an_at_sign_is_kept_whole(inventory, model_id, model):
    accounts = Accounts(TWO)
    owner = Owner(accounts)
    with plugin(accounts):
        await agent_for(owner, 's').set_session_model(model_id=model_id, session_id='s')
    assert owner.mutations == [('s', {'model': model, 'provider': CODEX})]


@pytest.mark.asyncio
@pytest.mark.parametrize('suffix', ['BAD KEY', '', '1work', 'w' * 41])
async def test_an_account_key_of_the_wrong_shape_is_refused_with_a_sentence(inventory, suffix):
    accounts = Accounts(TWO)
    owner = Owner(accounts)
    with plugin(accounts), pytest.raises(acp.RequestError, match='is not an account name'):
        await agent_for(owner, 's').set_session_model(
            model_id=f'openai-codex:gpt-6-mini@account={suffix}', session_id='s')
    assert owner.mutations == [] and accounts.commands == []


@pytest.mark.asyncio
@pytest.mark.parametrize('label, shown_label', [('', 'work'), (None, 'work'), ('Client\nwork\t2', 'Client work 2'),
                                                ('x' * 300, 'x' * 40)], ids=['empty', 'none', 'lines', 'long'])
async def test_a_label_is_one_short_line_or_the_key(inventory, label, shown_label):
    accounts = Accounts({CODEX: {'personal': 'Personal', 'work': label}})
    with plugin(accounts):
        _, rows = await shown(agent_for(Owner(accounts), 's'))
    assert rows[1][1] == f'gpt-6-codex · OpenAI Codex · {shown_label}'


@pytest.mark.asyncio
async def test_nine_accounts_give_six_rows_and_the_paying_one_is_among_them(inventory):
    accounts = Accounts({CODEX: {f'a{n}': f'A{n}' for n in range(9)}})
    accounts.pins[('s', CODEX)] = 'a8'
    with plugin(accounts):
        _, rows = await shown(agent_for(Owner(accounts), 's'))
    keys = [value.split('=')[1] for value, _ in rows if value.startswith('openai-codex:gpt-6-mini@')]
    assert keys == ['a8', 'a0', 'a1', 'a2', 'a3', 'a4']


@pytest.mark.asyncio
async def test_a_signed_out_account_the_plugin_still_lists_says_so(inventory):
    accounts = Accounts(TWO)
    accounts.signed_out = {'personal'}
    with plugin(accounts):
        _, rows = await shown(agent_for(Owner(accounts), 's'))
    assert rows[0][1] == 'gpt-6-codex · OpenAI Codex · Personal (signed out)'


def test_a_current_model_the_inventory_lacks_is_named_model_then_provider(inventory):
    state = model_state({'model': 'gpt-unlisted', 'provider': CLAUDE})
    assert state.available_models[0].name.startswith('gpt-unlisted · ')


def test_the_hook_is_a_name_plugins_may_register():
    from hermes_cli.plugins import VALID_HOOKS
    assert 'list_provider_accounts' in VALID_HOOKS


# A stand-in account plugin for a real gateway: pins by the ids its command is given, answers by the ids asked.
_PLUGIN = '''import json
from pathlib import Path
from hermes_constants import get_hermes_home


def _pins():
    path = Path(get_hermes_home()) / "pins.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def _command(args, session_id="", session_key="", **_):
    key = args.split()[-1]
    pins = _pins()
    for sid in (session_key, session_id):
        if key == "default":
            pins.pop(sid, None)
        else:
            pins[sid] = key
    (Path(get_hermes_home()) / "pins.json").write_text(json.dumps(pins))
    return "pinned " + key


def _accounts(provider="", session_ids=(), **_):
    if provider != "custom:second":
        return []
    pinned = next((_pins()[sid] for sid in session_ids if sid in _pins()), None)
    return [{"key": key, "label": key.title(), "current": key == (pinned or "home"), "pinned": key == pinned,
             "pin": "/pin " + key, "restore": "/pin " + (pinned or "default")} for key in ("home", "work")]


def register(ctx):
    ctx.register_command("pin", _command, description="Pin this session")
    ctx.register_hook("list_provider_accounts", _accounts)
'''


@pytest.fixture
def account_daemon(tmp_path, model_peer):
    root = Path(__file__).resolve().parents[2]
    home, user = tmp_path / 'state', tmp_path / 'user'
    home.mkdir(mode=0o700)
    user.mkdir()
    plugin_dir = home / 'plugins' / 'accounts-probe'
    plugin_dir.mkdir(parents=True)
    (plugin_dir / 'plugin.yaml').write_text("name: accounts-probe\nversion: '1.0'\n")
    (plugin_dir / '__init__.py').write_text(_PLUGIN)
    url = f'http://127.0.0.1:{model_peer.server_port}/v1'
    (home / 'config.yaml').write_text(json.dumps({
        'gateway': {'multiplex_profiles': False},
        'model': {'provider': 'custom', 'default': 'local-wire-stub', 'base_url': url},
        'providers': {'second': {'name': 'second', 'base_url': url.removesuffix('/v1') + '/second/v1',
                                 'api_key': 'loopback-only', 'default_model': 'second-model'}},
        'auxiliary': {'title_generation': {'enabled': False}}, 'plugins': {'enabled': ['accounts-probe']},
        'model_catalog': {'enabled': False}, 'models_dev': {'url': url.removesuffix('/v1') + '/offline'},
    }))
    env = child_env()
    env.update(HOME=str(user), USERPROFILE=str(user), HERMES_HOME=str(home), PYTHONPATH=str(root),
               OPENAI_API_KEY='loopback-only', OPENAI_BASE_URL=url, PYTHONUNBUFFERED='1',
               PYTHONDONTWRITEBYTECODE='1', HERMES_ACP_SKIP_CONFIGURED_MCP='1')
    with gateway_process(root, home, env, barrier=False) as (_process, descriptor):
        yield home, descriptor, env, root


def _model_picker(reply):
    picker = next(option for option in reply['result']['configOptions'] if option.get('category') == 'model')
    return picker['currentValue'], {choice['value']: choice['name'] for choice in picker['options']}


@pytest.mark.platforms('linux')
@pytest.mark.asyncio
async def test_a_pick_over_the_real_wire_pins_that_session_and_names_the_account(account_daemon, tmp_path,
                                                                               model_peer):
    home = account_daemon[0]
    async with editor(account_daemon, tmp_path) as editor_wire:
        await editor_wire.rpc('initialize', protocolVersion=1, clientCapabilities={})
        first = await editor_wire.rpc('session/new', cwd=str(tmp_path), mcpServers=[])
        second = await editor_wire.rpc('session/new', cwd=str(tmp_path), mcpServers=[])
        sid, other = first['result']['sessionId'], second['result']['sessionId']
        rows = _model_picker(first)[1]
        assert rows['custom:second:second-model@account=work'] == 'second-model · second · Work', rows
        picked = await editor_wire.rpc('session/set_config_option', sessionId=sid, configId='model',
                                       value='custom:second:second-model@account=work')
        current, _rows = _model_picker(picked)
        assert current == 'custom:second:second-model@account=work', picked
        pins = json.loads((home / 'pins.json').read_text())
        # Under the route and the transcript id, as the account plugin's own command stores them.
        assert sid in pins and len(pins) == 2 and set(pins.values()) == {'work'} and other not in pins, pins
        assert set(session_pin_ids(home, sid)) == set(pins), pins  # the route comes from the creation receipt
        turn = await editor_wire.rpc('session/prompt', sessionId=sid, prompt=[{'type': 'text', 'text': 'WS_SHARED'}])
        assert turn['result']['stopReason'] == 'end_turn', turn
        assert model_peer.requests[-1]['model'] == 'second-model'
        untouched = await editor_wire.rpc('session/load', sessionId=other, cwd=str(tmp_path), mcpServers=[])
        listed = [value for value in _model_picker(untouched)[1] if value.startswith('custom:second:second-model@')]
        assert listed == ['custom:second:second-model@account=home', 'custom:second:second-model@account=work']
