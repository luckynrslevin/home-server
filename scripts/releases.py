#!/usr/bin/env python3
"""Find new releases of this project on GitHub and install them.

    releases.py check                look for releases, for the dashboard
    releases.py run                  started by systemd: the major release an admin
                                     asked for on the dashboard, else (at night)
                                     the newest release of the same major version
    releases.py upgrade [--major] [--without-backup]
                                     homeserver.sh upgrade
    releases.py finish               report a run that was cut off

Runs as the admin user. Before every upgrade there is a backup; if it fails,
nothing is changed. A host that follows a branch is left alone. See
docs/Releases.md.
"""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
import re
import smtplib
import socket
import ssl
import subprocess
import sys
import time
import urllib.request
from email.message import EmailMessage

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config_file  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.environ.get("HOMESERVER_CONFIG") or os.path.expanduser("~/.config/homeserver/config.yml")
STATE_DIR = os.environ.get("RELEASES_STATE", "/var/lib/home-server-releases")
STATE = os.path.join(STATE_DIR, "state.json")  # the dashboard reads it: no secrets
REQUEST = os.path.join(os.environ.get("ACCOUNTS_SPOOL", "/run/home-server-accounts"), "upgrade.json")
SOURCE = "https://api.github.com/repos/luckynrslevin/home-server/releases?per_page=100"
LOG_HINT = "Log: journalctl -u home-server-upgrade"


class UpgradeError(Exception):
    """retry: nothing was changed, the next night may try again."""

    def __init__(self, message, retry=False):
        super().__init__(message)
        self.retry = retry


def config():
    return yaml.safe_load(config_file.read(CONFIG)) or {}


def number(tag):
    """'v3.1.0' -> (3, 1, 0); None for a branch or a pre-release."""
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", str(tag or ""))
    return match and tuple(int(part) for part in match.groups())


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load():
    try:
        with open(STATE) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def update(**changes):
    """Change parts of the state; the check and an upgrade may do so at the same time."""
    with open(os.path.join(STATE_DIR, ".state.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = {**load(), **changes}
        with open(STATE + ".new", "w") as handle:
            json.dump(state, handle, indent=1)
        os.chmod(STATE + ".new", 0o644)
        os.replace(STATE + ".new", STATE)
    return state


@contextlib.contextmanager
def only_one():
    """Yields False while another upgrade is running."""
    with open(os.path.join(STATE_DIR, ".run.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


# --------------------------------------------------------------------- releases
def published(source):
    """The releases on GitHub, without drafts and pre-releases."""
    request = urllib.request.Request(source, headers={"User-Agent": "home-server", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        entries = json.load(answer)
    return [{"tag": e["tag_name"], "url": str(e.get("html_url") or "")} for e in entries
            if number(e.get("tag_name")) and not e.get("draft") and not e.get("prerelease")]


def offers(current, releases):
    """(newest of the same major version, newest of the next one); None if there is none.

    One major version at a time: each may convert data for the next."""
    have = number(current)
    newer = sorted((r for r in releases if number(r["tag"]) > have), key=lambda r: number(r["tag"]))
    minor = [r for r in newer if number(r["tag"])[0] == have[0]]
    major = [r for r in newer if number(r["tag"])[0] > have[0]]
    major = [r for r in major if number(r["tag"])[0] == number(major[0]["tag"])[0]]
    return (minor[-1] if minor else None), (major[-1] if major else None)


def check():
    """Look for releases and store the result. Without network the last result stays."""
    settings = config()
    current = str(settings.get("home_server_release") or "")
    state = load()
    changes = {"current": current, "minor": None, "major": None, "error": ""}
    if state.get("current") != current:
        changes["failed"] = []
        # The note on the dashboard about an upgrade that has been repaired.
        if (state.get("run") or {}).get("state") == "failed":
            changes["run"] = None
    if number(current):
        try:
            changes["minor"], changes["major"] = offers(
                current, published(str(settings.get("home_server_releases_url") or SOURCE)))
            changes["checked"] = now()
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Could not look for releases: {error}", file=sys.stderr)
            changes["error"] = f"{type(error).__name__}: {error}"
            if state.get("current") == current:
                changes.update(minor=state.get("minor"), major=state.get("major"))
    finish()
    return update(**changes)


def finish():
    """A run that is marked as running, although nobody runs it, was cut off."""
    run = load().get("run") or {}
    if run.get("state") != "running":
        return
    with only_one() as free:
        if free:
            message = (f"The upgrade to {run.get('release')} was interrupted. {LOG_HINT}. "
                       f"To finish it: homeserver.sh apply -r {run.get('release')}")
            update(run={**run, "state": "failed", "finished": now(), "message": message},
                   failed=sorted({*load().get("failed", []), run.get("release", "")}))
            mail(run.get("release"), message)


# ---------------------------------------------------------------------- upgrade
def call(*argv):
    print("+", " ".join(argv), flush=True)
    return subprocess.run(argv, stdin=subprocess.DEVNULL, cwd=os.path.expanduser("~")).returncode


def wait_for_container_updates():
    """podman auto-update restarts containers at midnight."""
    for _ in range(60):
        if subprocess.run(["pgrep", "-f", "podman auto-update"], stdout=subprocess.DEVNULL).returncode:
            return
        time.sleep(30)
    raise UpgradeError("podman auto-update has been running for half an hour; nothing was changed.", retry=True)


def install(tag, major, without_backup=False):
    run = {"state": "running", "release": tag, "major": major, "started": now(), "message": ""}

    def step(name):
        print(f"== {tag}: {name}", flush=True)
        update(run={**run, "step": name})

    step("prepare")
    wait_for_container_updates()
    if without_backup:
        print("No backup is made.", flush=True)
    else:
        if "backup" not in (config().get("platform_services") or []):
            raise UpgradeError("This host has no backup; nothing was changed. On the server: "
                               "homeserver.sh upgrade --without-backup", retry=True)
        step("backup")
        # Waits, also for a backup that is running already.
        if call("sudo", "systemctl", "start", "home-server-backup.service"):
            raise UpgradeError("The backup before the upgrade failed; nothing was changed. "
                               "Log: journalctl -u home-server-backup", retry=True)
        if major and call("sudo", "/usr/local/bin/home-server-backup", "keep", tag):
            raise UpgradeError("The backup before the upgrade could not be marked to be kept; "
                               "nothing was changed.", retry=True)
    step("install")
    # Replaces this checkout, and stores the release in the config file when
    # it succeeded.
    if call("bash", os.path.join(REPO, "homeserver.sh"), "apply", "-r", tag):
        raise UpgradeError(f"Installing {tag} failed. {LOG_HINT}. Once the cause is fixed: "
                           f"homeserver.sh apply -r {tag}. The way back: docs/Releases.md.")
    update(run={**run, "state": "done", "finished": now()}, failed=[])


def upgrade(tag, major, without_backup=False):
    """Install a release and report the result; returns the exit code."""
    with only_one() as free:
        if not free:
            print("Another upgrade is running.", file=sys.stderr)
            return 1
        try:
            install(tag, major, without_backup)
        except (UpgradeError, OSError) as error:
            print(f"ERROR: {error}", file=sys.stderr, flush=True)
            state = load()
            failed = set(state.get("failed") or [])
            if not getattr(error, "retry", False):
                failed.add(tag)
            update(run={**(state.get("run") or {}), "state": "failed", "finished": now(), "message": str(error)},
                   failed=sorted(failed))
            mail(tag, str(error))
            code = 1
        else:
            code = 0
    if code == 0:
        check()
        print(f"{tag} is installed. home_server_release in {CONFIG} has changed: update your master copy.")
    call("sudo", "systemctl", "start", "--no-block", "home-server-dashboard.service")
    return code


def mail(tag, text):
    settings = config()
    if not settings.get("smtp_host"):
        return
    message = EmailMessage()
    message["Subject"] = f"[home-server] Upgrade to {tag} FAILED on {socket.gethostname()}"
    message["From"] = settings["smtp_from"]
    message["To"] = settings.get("backup_alert_recipient") or settings["smtp_from"]
    message.set_content(text + "\n")
    try:
        with smtplib.SMTP(settings["smtp_host"], int(settings.get("smtp_port") or 587), timeout=60) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(settings["smtp_username"], settings["smtp_password"])
            server.send_message(message)
    except (OSError, KeyError, smtplib.SMTPException) as error:
        print(f"The mail was not sent: {error}", file=sys.stderr)


def take_request():
    """The release an admin asked for on the dashboard. It comes from an
    unprivileged web service: only a release the check has found is accepted."""
    try:
        with open(REQUEST) as handle:
            return str(json.loads(handle.read(4096))["release"])
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(REQUEST)


def run():
    wanted = take_request()
    state = check()
    if wanted is not None:
        if state["error"] or not state["major"] or state["major"]["tag"] != wanted:
            update(run={"state": "failed", "release": "", "major": True, "finished": now(), "message":
                        "This release is not on offer (any more); nothing was changed. Reload the page."})
            return 1
        return upgrade(wanted, major=True)
    minor = state["minor"]
    if state["error"] or not minor or config().get("home_server_auto_upgrade") is False:
        return 0
    if minor["tag"] in state.get("failed", []):
        print(f"{minor['tag']} failed before and is not tried again automatically.")
        return 0
    return upgrade(minor["tag"], major=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["check", "run", "upgrade", "finish"])
    parser.add_argument("--major", action="store_true")
    parser.add_argument("--without-backup", action="store_true")
    args = parser.parse_args()
    if not os.path.isdir(STATE_DIR):
        sys.exit(f"{STATE_DIR} is missing. Run: homeserver.sh apply")
    os.environ["PATH"] = os.path.expanduser("~/.local/bin") + ":" + os.environ.get("PATH", "/usr/bin")
    if args.command == "finish":
        return finish()
    if args.command == "run":
        return run()
    state = check()
    if args.command == "check":
        return 1 if state["error"] else 0
    if state["error"]:
        sys.exit(f"Could not look for releases: {state['error']}")
    offer = state["major"] if args.major else state["minor"]
    if not offer:
        print(f"No newer release ({state['current']} is installed).")
    if state["major"] and not args.major:
        print(f"There is a new major version, {state['major']['tag']}: {state['major']['url']}\n"
              "Read its notes, then: homeserver.sh upgrade --major")
    return upgrade(offer["tag"], args.major, args.without_backup) if offer else 0


if __name__ == "__main__":
    sys.exit(main())
