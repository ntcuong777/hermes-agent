"""``gateway.launchd_label``: a client finds the launchd service another tool installed.

Every test goes through ``_launchd``, so one also fails when the call line there is lost in a merge.
``launchctl`` is a small program on PATH that prints what each label's file holds.
"""
from __future__ import annotations

import logging
import os
import pwd
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from hermes_cli import gateway_declared_launchd as declared
from hermes_cli import gateway_runtime_service as service

LABEL = "org.nix-darwin.hermes-gateway"
pytestmark = pytest.mark.platforms("posix")

#: ``launchctl print <domain>/<label>``: the answer is a file named after the label, missing means 113.
#: ``<label>.after`` holds how many prints say "not loaded" first.
LAUNCHCTL = """#!{python}
import sys
from pathlib import Path
state = Path({state!r})
with (state / "calls").open("a") as calls:
    calls.write(" ".join(sys.argv[1:]) + "\\n")
domain, uid, label = sys.argv[-1].split("/")
answer, after = state / label, state / (label + ".after")
if domain != "gui" or not answer.exists():
    sys.exit(113)
left = int(after.read_text()) if after.exists() else 0
if left:
    after.write_text(str(left - 1))
    sys.exit(113)
print(answer.read_text())
"""


class Mac:
    def __init__(self, root: Path) -> None:
        self.root, self.home, self.state = root, root / ".hermes", root / "state"
        self.home.mkdir(mode=0o700)
        self.state.mkdir()

    def configure(self, text: str = f"gateway:\n  launchd_label: {LABEL}\n") -> None:
        (self.home / "config.yaml").write_text(text, encoding="utf-8")

    def install(self) -> None:
        plist = self.root / "Library/LaunchAgents" / f"{LABEL}.plist"
        plist.parent.mkdir(parents=True)
        plist.write_text("not read", encoding="utf-8")

    def load(self, *, state: str = "running", argv: tuple[str, ...] = ("/nix/store/x/bin/hermes", "gateway", "run", "--external-supervisor"),
             home: Path | None = None, after: int = 0) -> None:
        arguments = "\n".join(f"\t\t{arg}" for arg in argv)
        (self.state / LABEL).write_text(
            f"gui/1/{LABEL} = {{\n\tstate = {state}\n\tprogram = {argv[0]}\n\targuments = {{\n{arguments}\n\t}}\n"
            f"\tenvironment = {{\n\t\tHERMES_HOME => {home or self.home}\n\t\tHERMES_SUPERVISED_CHILD => 1\n\t}}\n}}",
            encoding="utf-8")
        (self.state / f"{LABEL}.after").write_text(str(after), encoding="utf-8")

    def find(self) -> service.ExistingService | None:
        return service._launchd(self.home, time.monotonic() + 20)

    def asked(self) -> list[str]:
        calls = self.state / "calls"
        return [line.rsplit("/", 1)[1] for line in calls.read_text().splitlines()] if calls.exists() else []


@pytest.fixture
def mac(tmp_path, monkeypatch) -> Mac:
    found = Mac(tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(found.home))
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(tmp_path), pw_name="owner"))
    launchctl = tmp_path / "bin" / "launchctl"
    launchctl.parent.mkdir()
    launchctl.write_text(LAUNCHCTL.format(python=sys.executable, state=str(found.state)), encoding="utf-8")
    launchctl.chmod(0o755)
    monkeypatch.setenv("PATH", f"{launchctl.parent}{os.pathsep}{os.environ['PATH']}")
    return found


def kickstart(*, running: bool) -> service.ExistingService:
    return service.ExistingService("launchd", ("launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL}"), running)


@pytest.mark.parametrize("state,running", [("running", True), ("not running", False), ("spawn scheduled", False)])
def test_the_declared_service_is_found_under_its_own_label(mac, state, running):
    mac.configure()
    mac.install()
    mac.load(state=state)
    assert mac.find() == kickstart(running=running)
    assert mac.asked() == [LABEL], "Hermes' own label is not looked up"


def test_a_service_that_is_being_reloaded_is_waited_for(mac):
    """A rebuild unloads the job and loads it again; a client asking in between must not start its own."""
    mac.configure()
    mac.install()
    mac.load(after=2)
    assert mac.find() == kickstart(running=True)


def test_an_installed_service_that_never_loads_is_given_up_after_the_wait(mac, monkeypatch):
    monkeypatch.setattr(declared, "RELOAD_WAIT_S", 0.4)
    mac.configure()
    mac.install()
    started = time.monotonic()
    assert mac.find() is None
    assert time.monotonic() - started >= 0.4


def test_a_service_that_is_not_installed_is_not_waited_for(mac):
    mac.configure()
    assert mac.find() is None
    assert mac.asked().count(LABEL) == 1


@pytest.mark.parametrize("wrong", ["another program", "another home", "another profile"])
def test_a_job_that_is_not_this_homes_gateway_is_never_used(mac, caplog, wrong):
    mac.configure()
    mac.install()
    mac.load(**{"another program": {"argv": ("/bin/echo", "gateway", "run")},
                "another home": {"home": mac.root / "other" / ".hermes"},
                "another profile": {"home": mac.home / "profiles" / "work"}}[wrong])
    with caplog.at_level(logging.WARNING, logger=declared.__name__):
        assert mac.find() is None
    assert LABEL in caplog.text


@pytest.mark.parametrize("text", [
    None, "", "gateway: {}\n", "gateway: text\n", "gateway:\n  launchd_label: ''\n", "gateway:\n  launchd_label: true\n",
    "gateway:\n  launchd_label: [a]\n", "gateway:\n  launchd_label: a/b\n", "gateway:\n  launchd_label: a b\n",
    "gateway:\n  launchd_label: -k\n", "gateway: [unclosed\n",
], ids=["no config", "empty config", "no key", "gateway is text", "empty", "true", "a list", "a slash", "a space", "a flag",
        "not YAML"])
def test_without_a_usable_label_only_hermes_own_label_is_looked_up(mac, text):
    if text is not None:
        mac.configure(text)
    mac.install()
    mac.load()
    assert mac.find() is None
    assert mac.asked() and all(label.startswith("ai.hermes.gateway") for label in mac.asked())


def test_a_half_written_config_keeps_the_last_good_label(mac):
    """A rebuild or a checkout can be writing config.yaml while an open client asks."""
    from hermes_cli.config_effective import load_user_config_effective
    mac.configure()
    mac.install()
    mac.load()
    load_user_config_effective(mac.home / "config.yaml")  # any earlier read of the good file
    mac.configure("gateway: [unclosed\n")
    assert mac.find() == kickstart(running=True)
