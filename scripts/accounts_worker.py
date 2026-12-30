#!/usr/bin/env python3
"""Add the account requested on the dashboard (home-server-accounts.path).

    accounts_worker.py [finish]

Runs as the admin user, who owns the config file. The request comes from an
unprivileged web service, so everything in it is checked here. `finish` runs
when the unit stops and reports a run that was cut off.
"""
import fcntl
import json
import os
import subprocess
import sys

from accounts import problem
from edit_config import load, save

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.environ.get("HOMESERVER_CONFIG") or os.path.expanduser("~/.config/homeserver/config.yml")
SPOOL = os.environ.get("ACCOUNTS_SPOOL", "/run/home-server-accounts")
LOCK = os.path.expanduser("~/.cache/home-server/lock")
REQUEST = os.path.join(SPOOL, "request.json")
STATUS = os.path.join(SPOOL, "status.json")


def report(state, name="", message=""):
    tmp = STATUS + ".worker"
    with open(tmp, "w") as handle:
        json.dump({"state": state, "name": name, "message": message}, handle)
    os.replace(tmp, STATUS)


def take_request():
    """Read and delete the request: it holds a password."""
    try:
        with open(REQUEST) as handle:
            data = json.loads(handle.read(8192))
        return {key: str(data[key]).strip() if key != "password" else str(data[key])
                for key in ("name", "email", "password")}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    finally:
        try:
            os.unlink(REQUEST)
        except FileNotFoundError:
            pass


def add():
    account = take_request()
    if account is None:
        return report("failed", message="The request could not be read.")
    config = load(CONFIG)
    wrong = problem(account, config)
    if wrong:
        return report("failed", account["name"], f"Nothing was changed. {wrong}")
    report("running", account["name"])
    # Same lock as homeserver.sh. Taken until this process ends.
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    lock = open(LOCK, "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    config = load(CONFIG)
    # Never an administrator: those are added in the config file by hand.
    config["sso_users"].append({**account, "groups": ["users"]})
    save(CONFIG, config)
    env = {**os.environ, "HOMESERVER_CONFIG": CONFIG,
           "PATH": os.path.expanduser("~/.local/bin") + ":" + os.environ.get("PATH", "/usr/bin")}
    result = subprocess.run(["ansible-playbook", "playbooks/accounts.yml"], cwd=REPO, env=env)
    if result.returncode:
        return report("failed", account["name"],
                      "The account is in the config file, but setting it up in the apps failed. "
                      "Log: journalctl -u home-server-accounts-worker. "
                      "Once fixed, run ~/home-server/homeserver.sh apply on the server.")
    return report("done", account["name"])


def finish():
    try:
        with open(STATUS) as handle:
            status = json.load(handle)
    except (OSError, ValueError):
        return
    if status.get("state") == "running":
        report("failed", status.get("name", ""),
               "Setting up the account was interrupted. Check sso_users in the config file "
               "and run ~/home-server/homeserver.sh apply on the server.")


if __name__ == "__main__":
    os.umask(0o007)
    if sys.argv[1:] == ["finish"]:
        finish()
    else:
        add()
