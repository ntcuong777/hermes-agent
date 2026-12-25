"""Seam: the launchd service another tool installed for this home, named in config.yaml.

A client that finds no gateway looks only for Hermes' own ``ai.hermes.gateway`` label. Beside a service
under another label (nix-darwin's, say) it starts a gateway of its own, which that service then has to
kill, and every open client loses its connection. ``gateway.launchd_label`` names that service. Absent,
nothing here runs. Clients load no plugins, so the key is read in core. Calls: ``_launchd`` in
``gateway_runtime_service``; ``launchd_start``, ``launchd_restart``, ``launchd_install`` and
``_rewrite_stale_launchd_plist`` in ``gateway_launchd``; ``start_restart_replacement`` in
``gateway_supervised_restart``; ``_is_service_installed`` in ``gateway``; ``launchd_service_label`` in
``gateway.restart``.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hermes_cli.gateway_runtime_service import ExistingService

logger = logging.getLogger(__name__)

#: How long an installed service may stay unloaded before the client stops waiting for it. A rebuild unloads
#: the job, replaces its plist and loads it again. The client never loads it: it could load the old plist.
RELOAD_WAIT_S = 5.0
_POLL_S = 0.2
_START_S = 30.0
#: A restart first waits for the old process, and launchd gives that one up to 60 s.
_RESTART_S = 90.0
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def declared_launchd_label(home: Path) -> str | None:
    """``gateway.launchd_label`` of *home*'s config.yaml; None when absent, unreadable or not a label."""
    from hermes_cli.config_effective import load_user_config_effective
    try:
        section = load_user_config_effective(home / "config.yaml", backup=False).get("gateway")
    except Exception:  # a config the client cannot read declares nothing; the gateway reports it
        logger.debug("gateway.launchd_label config read failed", exc_info=True)
        return None
    label = section.get("launchd_label") if isinstance(section, dict) else None
    return label if isinstance(label, str) and _LABEL.fullmatch(label) else None


def declared_launchd_service(home: Path, deadline: float) -> ExistingService | None:
    """The declared service when launchd has it loaded and it runs *home*'s gateway, else None.

    None leaves the caller where it was without the key. A job that fails the identity check is never
    started or waited for: the warning says why.
    """
    label = declared_launchd_label(home)
    if label is None:
        return None
    import pwd
    from agent.deadline import poll_until
    from hermes_cli.gateway_runtime_service import ExistingService, _run
    from hermes_cli.gateway_runtime_service_identity import verify_launchd_loaded
    uid = os.getuid()  # windows-footgun: ok — native launchd only
    account = pwd.getpwuid(uid)
    target = f"gui/{uid}/{label}"

    def loaded_job() -> str | None:
        printed = _run(["launchctl", "print", target], deadline)
        return printed.stdout if printed.returncode == 0 else None

    installed = (Path(account.pw_dir) / "Library/LaunchAgents" / f"{label}.plist").exists()
    wait = min(RELOAD_WAIT_S, deadline - time.monotonic()) if installed else 0
    job = poll_until(loaded_job, wait, _POLL_S)
    if job is None:
        return None
    try:
        verify_launchd_loaded(job, home, uid=uid, username=account.pw_name)
    except ValueError as exc:
        logger.warning("gateway.launchd_label: %s is not used, it is not this home's gateway: %s",
                       label, getattr(exc, "check", None) or exc)
        return None
    return ExistingService("launchd", ("launchctl", "kickstart", target), "state = running" in job)


def start_declared_service(*, restart: bool = False) -> bool:
    """``hermes gateway start``: True when a service is declared, after starting that one. With *restart* a
    running service is restarted, not left alone.

    Exits 1 when launchctl fails or the service cannot be used, since Hermes' own service beside it would fight it for the gateway.
    """
    from hermes_cli.cli_output import print_error
    from hermes_constants import get_hermes_home
    home = get_hermes_home()
    label = declared_launchd_label(home)
    if label is None:
        return False
    service = declared_launchd_service(home, time.monotonic() + _START_S)
    if service is None:
        print_error(f"{label} (gateway.launchd_label in config.yaml) is not loaded in launchd, or does not run "
                    "this home's gateway.")
        print("  Load it with the tool that installed it. Hermes starts no service of its own beside it.")
        sys.exit(1)
    if service.running and not restart:
        print(f"✓ {label} is already running")
        return True
    *kickstart, target = service.start_argv
    argv = (*kickstart, "-k", target) if service.running else service.start_argv
    try:
        subprocess.run(argv, check=True, timeout=_RESTART_S if service.running else _START_S)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        print_error(f"{label} did not start: {exc}")
        sys.exit(1)
    print(f"✓ {'Restarted' if service.running else 'Started'} {label}")
    return True


def restart_declared_service() -> bool:
    """``hermes gateway restart``: True when a service is declared, after restarting it, or starting it when
    it does not run."""
    from gateway.status import get_running_pid
    from hermes_cli.gateway_supervised_restart import (
        gateway_declares_external_supervisor, restart_externally_supervised_gateway)
    if not service_is_declared():
        return False
    pid = get_running_pid()
    if pid and gateway_declares_external_supervisor(pid):
        restart_externally_supervised_gateway(pid)
        return True
    return start_declared_service(restart=True)


def service_is_declared() -> bool:
    """Whether the active home's config.yaml names a launchd service."""
    from hermes_constants import get_hermes_home
    return declared_launchd_label(get_hermes_home()) is not None


def skip_install_beside_declared_service() -> bool:
    """``hermes gateway install``: True, with a note, when a service is declared."""
    from hermes_constants import get_hermes_home
    label = declared_launchd_label(get_hermes_home())
    if label is None:
        return False
    print(f"The gateway service is {label} (gateway.launchd_label in config.yaml).")
    print("  Hermes installs none of its own beside it. Start it with: hermes gateway start")
    return True


def declared_job_label(environ: Mapping[str, str]) -> str | None:
    """The declared label when launchd started this process as that job, else None."""
    from hermes_constants import get_hermes_home
    job = environ.get("XPC_SERVICE_NAME")
    return job if job and job == declared_launchd_label(get_hermes_home()) else None
