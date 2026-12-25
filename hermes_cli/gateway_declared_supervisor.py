"""Seams for a gateway service Hermes did not install.

The first four functions are stubs the external-supervisor plugin replaces to read
``gateway.external_supervisor``. The systemd ones work without it: they leave a unit
file this account cannot write alone.
"""

from __future__ import annotations

import os
from pathlib import Path


def declared_external_supervisor() -> str | None:
    return None


def stop_if_declared() -> bool:
    return False


def note_externally_supervised(label: str) -> None:
    del label


def offer_restart_through_supervisor(label: str) -> None:
    del label


def unit_is_read_only(unit_path: Path, system: bool) -> bool:
    """True for an installed user unit this account cannot write: another tool owns the file.

    Home Manager links the unit from the read-only Nix store. Hermes then starts it as it is.
    """
    return not system and unit_path.exists() and not os.access(unit_path, os.W_OK)


def systemd_install_is_elsewhere(system: bool) -> bool:
    """``hermes gateway install`` on systemd: True, with a note, when another tool installs the service."""
    if stop_if_declared():
        return True
    from hermes_cli import gateway as gw
    unit_path = gw.get_systemd_unit_path(system=system)
    if not unit_is_read_only(unit_path, system):
        return False
    print(f"The gateway service is already installed at {unit_path}, by another tool: Hermes cannot write that file.")
    print("  Start it with: hermes gateway start")
    return True
