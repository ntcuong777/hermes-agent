"""``extensions``: the one bounded, namespaced area a plugin puts its own facts in on a session snapshot ``info``.

Core owns only this container; a plugin owns the meaning of its own key. A plugin answers through a session-lane seam
kind (``attach_info`` / ``complete_info``, ``gateway/session_lane_seam.py``) with
``info.setdefault("extensions", {})["<plugin-id>"] = {...}``. No plugin loaded: the key is absent and the reply is
the upstream reply. The fields around it stay closed, so a core typo is still caught, and the generated TypeScript and
OpenRPC show the area (they cannot show a field a plugin adds, which would make the wire depend on which plugins loaded).

Bounds (``docs/agents/hermes-customization-guide.md`` of the parent repo names them; change both together):

- at most ``MAX_PLUGINS`` plugin keys, each ``[a-z][a-z0-9_-]{0,31}``;
- at most ``MAX_FIELDS_PER_PLUGIN`` fields per plugin, each name ``[a-z][a-z0-9_]{0,31}``; a nested object follows the
  same two rules, a list holds at most ``MAX_LIST_ITEMS`` items;
- values are plain JSON only: null, bool, int, finite float, str up to ``MAX_STRING_CHARS``, list, object;
- containers nest at most ``MAX_DEPTH`` deep below the plugin's object;
- the whole area serializes to at most ``MAX_SERIALIZED_BYTES`` bytes (compact JSON, UTF-8).
"""

from __future__ import annotations

import json
import math
import re
from typing import Annotated, Any

from pydantic import BeforeValidator

from .base import JsonValue

MAX_PLUGINS = 8
MAX_FIELDS_PER_PLUGIN = 16
MAX_DEPTH = 3
MAX_SERIALIZED_BYTES = 4096
MAX_STRING_CHARS = 256
MAX_LIST_ITEMS = 16

# The plugin key charset is the one ``tui_gateway/status_bar_fields.py`` already uses for a segment id.
PLUGIN_KEY = re.compile(r"[a-z][a-z0-9_-]{0,31}")
FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")


def _first_problem(problems) -> str | None:
    return next((p for p in problems if p), None)


def _fields_problem(path: str, fields: dict, depth: int) -> str | None:
    """An object (a plugin's fields, or a nested one): its size, its names, then each value."""
    if len(fields) > MAX_FIELDS_PER_PLUGIN:
        return f"{path} has {len(fields)} fields, at most {MAX_FIELDS_PER_PLUGIN} fields"
    bad_name = next((k for k in fields if not (isinstance(k, str) and FIELD_NAME.fullmatch(k))), None)
    if bad_name is not None:
        return f"{path}: field name {bad_name!r} must match {FIELD_NAME.pattern}"
    return _first_problem(_value_problem(f"{path}.{k}", v, depth) for k, v in fields.items())


def _value_problem(path: str, value: Any, depth: int) -> str | None:
    """One value of a plugin field. ``depth`` counts containers from the plugin's object (its fields are depth 1)."""
    if value is None or isinstance(value, (bool, int)):
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else f"{path} must be a finite number"
    if isinstance(value, str):
        return f"{path} is longer than {MAX_STRING_CHARS} characters" if len(value) > MAX_STRING_CHARS else None
    if isinstance(value, (list, dict)) and depth > MAX_DEPTH:
        return f"{path} is nested deeper than {MAX_DEPTH} levels"
    if isinstance(value, list):
        if len(value) > MAX_LIST_ITEMS:
            return f"{path} holds more than {MAX_LIST_ITEMS} items"
        return _first_problem(_value_problem(f"{path}[{i}]", v, depth + 1) for i, v in enumerate(value))
    if isinstance(value, dict):
        return _fields_problem(path, value, depth + 1)
    return f"{path} is a {type(value).__name__}: plain JSON only"


def _plugin_problem(key: Any, fields: Any) -> str | None:
    if not (isinstance(key, str) and PLUGIN_KEY.fullmatch(key)):
        return f"plugin key {key!r} must match {PLUGIN_KEY.pattern}"
    path = f"extensions[{key!r}]"
    if not isinstance(fields, dict):
        return f"{path} must be an object"
    return _fields_problem(path, fields, 1)


def _shape_problem(value: Any) -> str | None:
    if not isinstance(value, dict):
        return "extensions must be an object keyed by plugin id"
    if len(value) > MAX_PLUGINS:
        return f"extensions holds {len(value)} plugins, at most {MAX_PLUGINS} plugins"
    return _first_problem(_plugin_problem(k, v) for k, v in value.items())


def _size_problem(value: dict) -> str | None:
    size = len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return f"extensions serialize to {size} bytes, at most {MAX_SERIALIZED_BYTES} bytes" if size > MAX_SERIALIZED_BYTES else None


def extensions_problem(value: Any) -> str | None:
    """The first way ``value`` breaks the bounds, in words; ``None`` when it fits. Shape is judged before size so
    a value JSON cannot hold is named as such, never raised from ``json.dumps``."""
    return _shape_problem(value) or _size_problem(value)


def _checked(value: Any) -> Any:
    problem = extensions_problem(value)
    if problem is not None:
        raise ValueError(problem)
    return value


Extensions = Annotated[dict[str, dict[str, JsonValue]], BeforeValidator(_checked)]

__all__ = ["Extensions", "extensions_problem", "MAX_PLUGINS", "MAX_FIELDS_PER_PLUGIN", "MAX_DEPTH",
           "MAX_SERIALIZED_BYTES", "MAX_STRING_CHARS", "MAX_LIST_ITEMS"]
