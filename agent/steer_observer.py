"""Optional, text-free observation of a steer reaching the live message list.

The receipt belongs to a buffer part. A drain is reversible and is not a delivery.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, NamedTuple
from uuid import uuid4

log = logging.getLogger(__name__)


class Observer(NamedTuple):
    key: str
    notify: Callable[[], None]


def observer(verb: str, publish: Callable) -> Observer | None:
    if verb != 'steer':
        return None
    try:
        from hermes_cli.plugins import invoke_hook
        if any(result is True for result in invoke_hook('observe_steer_injection') or ()):
            key = uuid4().hex
            return Observer(key, lambda: publish({'steer_id': key}))
    except Exception:
        log.warning('Steer observer unavailable', exc_info=True)
    return None


def ack(watch: Observer | None) -> dict[str, str]:
    return {'steer_id': watch.key} if watch else {}


def kwargs(method: Callable, watch: Observer | None) -> dict[str, Observer]:
    from agent.interrupt_control import InterruptControlMixin
    if watch and getattr(method, '__func__', None) is InterruptControlMixin.steer:
        return {'observer': watch}
    return {}


def appended(agent: Any, text: str) -> None:
    drained, parts = getattr(agent, '__dict__', {}).get('_steer_last_drain', (None, ()))
    if drained != text:
        return
    for part in parts:
        if watch := getattr(part, 'observer', None):
            try:
                watch.notify()
            except Exception:
                log.warning('Steer observation failed after append', exc_info=True)
