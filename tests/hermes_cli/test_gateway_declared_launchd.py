"""``gateway.launchd_label``: Hermes works with the launchd service another tool installed.

Every test goes through the upstream function that calls the seam, so one also fails when a call line is
lost in a merge.
``launchctl`` is a small program on PATH that prints what each label's file holds.
"""
from __future__ import annotations

import logging
import os
import pwd
import subprocess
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


# ``hermes gateway start`` / ``install``: with a declared service, Hermes writes none of its own.

def own_plists(mac: Mac) -> list[Path]:
    return [path for path in mac.root.rglob("*.plist") if path.stem != LABEL]


@pytest.fixture
def cli(mac, monkeypatch):
    """``hermes gateway <verb>`` on a Mac, down to ``launchctl``."""
    from hermes_cli import gateway as gw
    monkeypatch.setenv("HOME", str(mac.root))
    # The writers' own temp-home refusal would hide a missing guard: every test home is a temp dir.
    monkeypatch.setattr(gw.gateway_service_owner, "refuse_service_write", lambda *a, **k: False)
    monkeypatch.setattr(gw, "_prepare_service_launcher", lambda *a, **k: None)
    monkeypatch.setattr(gw, "get_launchd_plist_path", lambda: mac.root / "Library/LaunchAgents/ai.hermes.gateway.plist")
    return lambda verb: gw._service_call("launchd", verb) if verb != "install" else gw.launchd_install(force=True)


def test_gateway_start_starts_the_declared_service(mac, cli, capsys):
    mac.configure()
    mac.load(state="not running")
    cli("start")
    assert f"kickstart gui/{os.getuid()}/{LABEL}" in (mac.state / "calls").read_text().splitlines()
    assert LABEL in capsys.readouterr().out
    assert own_plists(mac) == []


def test_gateway_start_leaves_a_running_declared_service_alone(mac, cli, capsys):
    mac.configure()
    mac.load()
    cli("start")
    assert "kickstart" not in (mac.state / "calls").read_text()
    assert "already running" in capsys.readouterr().out
    assert own_plists(mac) == []


@pytest.mark.parametrize("job", ["not loaded", "another program"])
def test_gateway_start_fails_when_the_declared_service_cannot_be_used(mac, cli, capsys, job):
    mac.configure()
    if job == "another program":
        mac.load(argv=("/usr/bin/sleep", "60"))
    with pytest.raises(SystemExit) as stopped:
        cli("start")
    assert stopped.value.code == 1
    assert LABEL in "".join(capsys.readouterr())
    assert "kickstart" not in (mac.state / "calls").read_text()
    assert own_plists(mac) == []


def test_gateway_install_installs_nothing_beside_a_declared_service(mac, cli, capsys):
    mac.configure()
    mac.load()
    cli("install")
    assert LABEL in capsys.readouterr().out
    assert own_plists(mac) == []


def leftover_plist(mac: Mac) -> Path:
    """The second service an older ``gateway start`` wrote."""
    plist = mac.root / "Library/LaunchAgents/ai.hermes.gateway.plist"
    plist.parent.mkdir(parents=True)
    plist.write_text("<plist>old</plist>", encoding="utf-8")
    return plist


def test_gateway_restart_restarts_the_running_declared_service(mac, cli, monkeypatch):
    from hermes_cli import gateway_supervised_restart as supervised
    mac.configure()
    mac.load()
    leftover = leftover_plist(mac)
    restarted = []
    monkeypatch.setattr("gateway.status.get_running_pid", lambda *a, **k: 4242)
    monkeypatch.setattr(supervised, "gateway_declares_external_supervisor", lambda pid, home=None: True)
    monkeypatch.setattr(supervised, "restart_externally_supervised_gateway", restarted.append)
    cli("restart")
    assert restarted == [4242]
    assert leftover.read_text() == "<plist>old</plist>"
    assert mac.asked() == []


def test_gateway_restart_starts_the_stopped_declared_service(mac, cli, monkeypatch):
    mac.configure()
    mac.load(state="not running")
    monkeypatch.setattr("gateway.status.get_running_pid", lambda *a, **k: None)
    cli("restart")
    assert mac.asked()[-1] == LABEL
    assert "kickstart" in (mac.state / "calls").read_text()
    assert own_plists(mac) == []


def test_gateway_restart_restarts_the_declared_service_beside_a_gateway_of_a_client(mac, cli, monkeypatch, capsys):
    """The service runs, but the live gateway is not its own: "already running" would restart nothing."""
    from hermes_cli import gateway_supervised_restart as supervised
    mac.configure()
    mac.load()
    monkeypatch.setattr("gateway.status.get_running_pid", lambda *a, **k: 4242)
    monkeypatch.setattr(supervised, "gateway_declares_external_supervisor", lambda pid, home=None: False)
    cli("restart")
    assert f"kickstart -k gui/{os.getuid()}/{LABEL}" in (mac.state / "calls").read_text().splitlines()
    assert "already running" not in capsys.readouterr().out


def test_gateway_start_reports_a_launchctl_failure(mac, cli, monkeypatch, capsys):
    mac.configure()
    mac.load(state="not running")
    real_run = subprocess.run

    def run(argv, **kwargs):
        if argv[:2] == ["launchctl", "kickstart"] or argv[:2] == ("launchctl", "kickstart"):
            raise subprocess.CalledProcessError(37, argv)
        return real_run(argv, **kwargs)
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SystemExit) as stopped:
        cli("start")
    assert stopped.value.code == 1
    assert LABEL in "".join(capsys.readouterr())


def test_the_manual_restart_starts_the_declared_service_instead_of_a_gateway(mac, cli, monkeypatch):
    from hermes_cli import gateway as gw
    from hermes_cli.gateway_supervised_restart import start_restart_replacement
    mac.configure()
    mac.load(state="not running")
    monkeypatch.setattr(gw, "run_gateway", lambda *a, **k: pytest.fail("a second gateway was started"))
    start_restart_replacement(SimpleNamespace(detach=False), force=False)
    assert "kickstart" in (mac.state / "calls").read_text()


def test_a_leftover_plist_is_not_refreshed_beside_a_declared_service(mac, cli):
    from hermes_cli import gateway as gw
    mac.configure()
    leftover = leftover_plist(mac)
    assert gw.refresh_launchd_plist_if_needed() is False
    assert leftover.read_text() == "<plist>old</plist>"


def test_setup_starts_the_declared_service_as_an_installed_one(mac, cli, monkeypatch, capsys):
    from hermes_cli import gateway as gw
    from hermes_cli.gateway_setup_service import ensure_gateway_service
    mac.configure()
    mac.load(state="not running")
    monkeypatch.setattr("hermes_constants.is_container", lambda: False)
    monkeypatch.setattr(gw, "is_macos", lambda: True)
    monkeypatch.setattr(gw, "supports_systemd_services", lambda: False)
    monkeypatch.setattr(gw, "find_gateway_pids", lambda *a, **k: [])
    monkeypatch.setattr(gw, "_served_profile_needs_no_service", lambda: False)
    assert ensure_gateway_service("setup", interactive=True) is True
    assert "kickstart" in (mac.state / "calls").read_text()
    assert "did not complete" not in capsys.readouterr().out


def test_the_setup_wizard_starts_the_declared_service_and_offers_no_install(mac, cli, monkeypatch):
    from hermes_cli import gateway as gw
    mac.configure()
    mac.load(state="not running")
    asked: list[str] = []
    monkeypatch.setattr(gw, "is_macos", lambda: True)
    monkeypatch.setattr(gw, "supports_systemd_services", lambda: False)
    monkeypatch.setattr(gw, "find_gateway_pids", lambda *a, **k: [])
    monkeypatch.setattr(gw, "_served_profile_needs_no_service", lambda: False)
    monkeypatch.setattr(gw, "prompt_yes_no", lambda question, *a, **k: asked.append(question.strip()) or True)
    monkeypatch.setattr(gw, "_wizard_install_service", lambda backend: asked.append("installed"))
    gw._wizard_post_setup()
    assert asked == ["Start the gateway service?"]
    assert "kickstart" in (mac.state / "calls").read_text()
    assert own_plists(mac) == []


@pytest.mark.parametrize("verb", ["start", "install"])
def test_without_a_declared_service_hermes_still_writes_its_own(mac, cli, verb):
    mac.configure("model: {default: x}\n")
    with pytest.raises(subprocess.CalledProcessError):  # the fake launchctl knows no `bootstrap`: the plist is written before it
        cli(verb)
    assert [path.stem for path in own_plists(mac)] == ["ai.hermes.gateway"]


# The gateway fits its shutdown inside launchd's limit under the declared label too.

@pytest.mark.parametrize("platform,config,xpc,expected", [
    ("darwin", LABEL, LABEL, 20.0),
    ("darwin", LABEL, "application.com.example.ide.123", None),  # an IDE's terminal, not the service
    ("darwin", LABEL, "0", None),
    ("darwin", "", LABEL, None),
    ("darwin", LABEL, "ai.hermes.gateway", 20.0),
    ("linux", LABEL, LABEL, None),
])
def test_the_exit_timeout_is_read_for_the_declared_job(mac, platform, config, xpc, expected):
    from gateway.restart import read_launchd_exit_timeout_s
    mac.configure(f"gateway:\n  launchd_label: '{config}'\n")
    asked = []

    def run(argv, **_kwargs):
        asked.append(argv[-1])
        return SimpleNamespace(returncode=0, stdout="\texit timeout = 20\n")

    assert read_launchd_exit_timeout_s(environ={"XPC_SERVICE_NAME": xpc}, uid=501, run=run, platform=platform) == expected
    assert asked == ([f"gui/501/{xpc}"] if expected else [])
