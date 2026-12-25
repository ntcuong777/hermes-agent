"""Seams for a gateway service Hermes did not install.

runtime-custom reads ``gateway.external_supervisor``. Absent, nothing is declared
and install proceeds.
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


def skip_install_over_read_only_unit(unit_path: Path, system: bool) -> bool:
    """``hermes gateway install``: True, with a note, when the unit is another tool's file."""
    if not unit_is_read_only(unit_path, system):
        return False
    print(f"The gateway service is already installed at {unit_path}, by another tool: Hermes cannot write that file.")
    print("  Start it with: hermes gateway start")
    return True
