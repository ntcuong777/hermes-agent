"""Seams for a systemd gateway unit Hermes did not install: a unit file this account cannot write is left alone."""

from __future__ import annotations

import os
from pathlib import Path


def unit_is_read_only(unit_path: Path, system: bool) -> bool:
    """True for an installed user unit this account cannot write: another tool owns the file.

    Home Manager links the unit from the read-only Nix store. Hermes then starts it as it is.
    """
    return not system and unit_path.exists() and not os.access(unit_path, os.W_OK)


def systemd_install_is_elsewhere(system: bool) -> bool:
    """``hermes gateway install`` on systemd: True, with a note, when another tool installs the service."""
    from hermes_cli import gateway as gw
    unit_path = gw.get_systemd_unit_path(system=system)
    if not unit_is_read_only(unit_path, system):
        return False
    print(f"The gateway service is already installed at {unit_path}, by another tool: Hermes cannot write that file.")
    print("  Start it with: hermes gateway start")
    return True
