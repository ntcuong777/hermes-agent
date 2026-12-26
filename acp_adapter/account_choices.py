"""Which account pays, in the editor's model picker.

A plugin answers ``list_provider_accounts`` (``hermes_cli/fork_hooks.py``) with the accounts of a provider; the
core names no plugin and reads no account store. With two or more, each model of that provider stands once for each
account, and the choice id ends in ``@account=<key>``. A pick of such an id runs the plugin's own command through
the gateway (``slash.exec``), so the pin lands under the ids the session's turns use."""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from acp.schema import ModelInfo, SessionModelState

from acp_adapter.model_catalog import _choice_provider
from hermes_cli.gateway_client import GatewayClient, GatewayClientError

logger = logging.getLogger(__name__)

HOOK = "list_provider_accounts"
MAX_ACCOUNTS_PER_PROVIDER = 6
MAX_LABEL_CHARS = 40
_ACCOUNT_KEY = re.compile(r"[a-z][a-z0-9_-]{0,39}")
_MARKER = "@account="
_SUFFIX = re.compile(_MARKER + r"([^@]*)\Z")


@dataclass(frozen=True, slots=True)
class ProviderAccount:
    """One usable account as the plugin answered it. The two commands are the plugin's own slash commands."""

    key: str
    label: str
    current: bool
    pinned: bool
    signed_out: bool
    pin_command: str
    restore_command: str


@dataclass(frozen=True, slots=True)
class PinBefore:
    """What the session's pin was before a pick, and the command that puts it back."""

    provider: str
    pinned_key: str | None
    restore_command: str


class AccountRefused(GatewayClientError):
    """A pick whose account could not be used. The message is a sentence for the person."""


def split_account_choice(model_id: str) -> tuple[str, str | None]:
    """``(choice id without the account, account key or None)``. Only an ending ``@account=...`` names an account,
    so a model name may hold ``@``. A key of the wrong shape raises ``AccountRefused``."""
    found = _SUFFIX.search(model_id)
    if found is None:
        return model_id, None
    if not _ACCOUNT_KEY.fullmatch(found[1]):
        raise AccountRefused(f"{found[1]!r} is not an account name (a lowercase letter, then letters, digits, - or "
                             "_, at most 40). The model was not changed.")
    return model_id[:found.start()], found[1]


def with_accounts(state: SessionModelState | None, model: str, home: Path,
                  session_id: str) -> SessionModelState | None:
    """``state`` with one row for each account of a provider that has two or more. Blocking.

    ``model`` is the session's current model name. The current id names the account that pays now; when the plugin
    marks none, the current row also stays as it is, so the picker still has its current value."""
    if state is None or not _has_plugin():
        return state
    ids = session_pin_ids(home, session_id)
    providers = {_provider_of(choice.model_id) for choice in state.available_models}
    providers |= {_provider_of(state.current_model_id)}
    listed = {provider: _listed(provider_accounts(provider, ids, model)) for provider in providers if provider}
    rows = [row for choice in state.available_models
            for row in _account_rows(choice, listed.get(_provider_of(choice.model_id), ()))]
    current_id = state.current_model_id
    accounts = listed.get(_provider_of(current_id), ())
    paying = next((account for account in accounts if account.current), None)
    if paying is not None:
        current_id = f"{current_id}{_MARKER}{paying.key}"
    elif accounts:
        rows = [*(choice for choice in state.available_models if choice.model_id == current_id), *rows]
    return state.model_copy(update={"available_models": rows, "current_model_id": current_id})


async def pin_account(client: GatewayClient, home: Path, session_id: str, provider: str, key: str) -> PinBefore:
    """Pin ``session_id`` to the account ``key`` of ``provider``; answers how to put the pin back.

    ``AccountRefused`` when the account is not listed or the plugin did not pin it; the pin is then as before."""
    ids = await asyncio.to_thread(session_pin_ids, home, session_id)
    accounts = await asyncio.to_thread(provider_accounts, provider, ids, "")
    wanted = next((account for account in accounts if account.key == key), None)
    if wanted is None:
        raise AccountRefused(f"{provider or 'this model'} has no usable account {key!r} here. "
                             "The model was not changed.")
    before = PinBefore(provider, _pinned_key(accounts), wanted.restore_command)
    said = await _run_command(client, session_id, wanted.pin_command)
    if _pinned_key(await asyncio.to_thread(provider_accounts, provider, ids, "")) == key:
        return before
    await restore_pin(client, home, session_id, before)
    raise AccountRefused(f"The account was not set, so the model was not changed. {said}".strip())


async def restore_pin(client: GatewayClient, home: Path, session_id: str, before: PinBefore) -> str | None:
    """Put the session's pin back as ``before`` found it. None when it is back, else a sentence for the person."""
    said = await _run_command(client, session_id, before.restore_command)
    ids = await asyncio.to_thread(session_pin_ids, home, session_id)
    accounts = await asyncio.to_thread(provider_accounts, before.provider, ids, "")
    if _pinned_key(accounts) == before.pinned_key:
        return None
    return f"The account of this session could not be put back. {said}".strip()


def provider_accounts(provider: str, session_ids: tuple[str, ...], model: str) -> tuple[ProviderAccount, ...]:
    """The plugin's usable accounts of ``provider`` for the session; empty with no plugin, no answer or an error.

    ``model`` is the model name the session runs, which may itself ask for an account; ``""`` when only the pins
    matter."""
    try:
        from hermes_cli.lifecycle import invoke_hook
        answers = invoke_hook(HOOK, provider=provider, session_ids=list(session_ids), model=model)
    except Exception:  # boundary: an account list must never fail the model list
        logger.debug("%s failed for %s", HOOK, provider, exc_info=True)
        return ()
    rows = next((answer for answer in answers if isinstance(answer, list) and answer), [])
    accounts = (_parse_account(row) for row in rows)
    return tuple({account.key: account for account in accounts if account is not None}.values())


def session_pin_ids(home: Path, session_id: str) -> tuple[str, ...]:
    """The ids a turn of this session asks a pin under: its route and its current transcript, which compression
    moves. The editor's own id alone when the store holds no creation receipt. Blocking."""
    from persistence.core.errors import STORE_FAILURES, AuthorityRefusal
    from persistence_assembly import open_persistence_reader, profile_scope, store_exists
    scope = profile_scope(home=Path(home))
    if not store_exists(scope):
        return (session_id,)
    try:
        with open_persistence_reader(scope.profile_dir) as persistence:
            binding = persistence.bindings.receipt(session_id)
    except (AuthorityRefusal, *STORE_FAILURES):
        logger.debug("No creation receipt read for ACP session %s", session_id, exc_info=True)
        return (session_id,)
    return (binding.route, str(binding.current_target))


def _has_plugin() -> bool:
    try:
        from hermes_cli.lifecycle import has_hook
        return has_hook(HOOK)
    except Exception:
        logger.debug("Could not look for %s", HOOK, exc_info=True)
        return False


def _parse_account(row: object) -> ProviderAccount | None:
    """A hook row, or None for one that cannot be offered: no usable key, or no command to pick it with."""
    if not isinstance(row, dict):
        return None
    key, pin, restore = row.get("key"), row.get("pin"), row.get("restore")
    if not (isinstance(key, str) and _ACCOUNT_KEY.fullmatch(key) and isinstance(pin, str) and pin
            and isinstance(restore, str) and restore):
        return None
    label = " ".join(str(row.get("label") or "").split())[:MAX_LABEL_CHARS].rstrip()
    return ProviderAccount(key=key, label=label or key, current=row.get("current") is True,
                           pinned=row.get("pinned") is True, signed_out=row.get("signed_out") is True,
                           pin_command=pin, restore_command=restore)


def _pinned_key(accounts: tuple[ProviderAccount, ...]) -> str | None:
    return next((account.key for account in accounts if account.pinned), None)


def _listed(accounts: tuple[ProviderAccount, ...]) -> tuple[ProviderAccount, ...]:
    """The accounts that get a row: none below two, else at most six with the paying one first."""
    if len(accounts) < 2:
        return ()
    return tuple(sorted(accounts, key=lambda account: not account.current)[:MAX_ACCOUNTS_PER_PROVIDER])


def _provider_of(model_id: str) -> str:
    return _choice_provider(model_id) if ":" in model_id else ""


def _account_rows(choice: ModelInfo, accounts: tuple[ProviderAccount, ...]) -> tuple[ModelInfo, ...]:
    """``model · provider · account`` rows for one picker row, or the row itself when there are none."""
    if not accounts:
        return (choice,)
    name = choice.name
    if " · " not in name:  # the single current-model row and named endpoints carry the model alone
        from hermes_cli.models import provider_label
        name = f"{name} · {provider_label(_provider_of(choice.model_id)).removeprefix('custom:')}"
    return tuple(
        ModelInfo(
            model_id=f"{choice.model_id}{_MARKER}{account.key}",
            name=f"{name} · {account.label}{' (signed out)' if account.signed_out else ''}",
            description=choice.description if account.current or choice.description is None
            else choice.description.removesuffix(" • current"),
        )
        for account in accounts)


async def _run_command(client: GatewayClient, session_id: str, command: str) -> str:
    """The plugin's slash command for this session, as any client runs it; answers what it said."""
    try:
        reply = await client.rpc("slash.exec", session_id=session_id, command=command)
    except GatewayClientError as exc:
        return f"The gateway refused the command: {exc}"
    return str(reply.get("output") or reply.get("notice") or "")
