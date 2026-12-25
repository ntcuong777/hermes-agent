"""Seam: the launchd service another tool installed for this home, named in config.yaml.

A client that finds no gateway looks only for Hermes' own ``ai.hermes.gateway`` label. Beside a service
under another label (nix-darwin's, say) it starts a gateway of its own, which that service then has to
kill, and every open client loses its connection. ``gateway.launchd_label`` names that service. Absent,
nothing here runs. Clients load no plugins, so the key is read in core. One call: ``_launchd`` in
``gateway_runtime_service``.
"""
from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hermes_cli.gateway_runtime_service import ExistingService

logger = logging.getLogger(__name__)

#: How long an installed service may stay unloaded before the client stops waiting for it. A rebuild unloads
#: the job, replaces its plist and loads it again. The client never loads it: it could load the old plist.
RELOAD_WAIT_S = 5.0
_POLL_S = 0.2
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
