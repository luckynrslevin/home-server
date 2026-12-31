#!/usr/bin/env python3
"""Take requests from the admins' dashboard: new accounts, upgrades and backups.

Runs without any rights of its own: it only stores the request, and
home-server-accounts-worker.service, home-server-upgrade.service or
home-server-backup-request.service checks and carries it out. Caddy passes
on requests of admins only and adds the token; other local processes can
reach the port too, but do not know it.
"""
import hmac
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer

SPOOL = os.environ.get("ACCOUNTS_SPOOL", "/run/home-server-accounts")
REQUEST = os.path.join(SPOOL, "request.json")
STATUS = os.path.join(SPOOL, "status.json")
UPGRADE = os.path.join(SPOOL, "upgrade.json")
BACKUP = os.path.join(SPOOL, "backup.json")
BACKUP_STATUS = os.environ.get("BACKUP_STATUS", "/var/lib/home-server-backup-status.json")
RELEASES = os.environ.get("RELEASES_STATE", "/var/lib/home-server-releases/state.json")
ORIGIN = os.environ["ACCOUNTS_ORIGIN"]
with open(os.path.join(os.environ["CREDENTIALS_DIRECTORY"], "token")) as _handle:
    TOKEN = _handle.read().strip()


def status():
    try:
        with open(STATUS) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {"state": "idle"}


def releases():
    try:
        with open(RELEASES) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def upgrade_status():
    if os.path.exists(UPGRADE):
        return {"state": "running", "step": "prepare"}
    return releases().get("run") or {"state": "idle"}


def backup_active():
    state = subprocess.run(["systemctl", "is-active", "home-server-backup.service"],
                           capture_output=True, text=True, check=False).stdout.strip()
    return state in ("active", "activating")


def backup_status():
    """Whether a backup runs, and which app it is at. The figures of the last
    one are on the page itself."""
    try:
        with open(BACKUP_STATUS) as handle:
            last = json.load(handle)
    except (OSError, ValueError):
        last = {}
    if os.path.exists(BACKUP) or backup_active():
        return {"state": "running", "current": last.get("current", "") if last.get("running") else ""}
    return {"state": "idle"}


def write(path, data):
    with open(path, "w") as handle:
        json.dump(data, handle)


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def answer(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        given = self.headers.get("X-Accounts-Token") or ""
        if TOKEN and hmac.compare_digest(given.encode(), TOKEN.encode()):
            return True
        self.answer(403, {"message": "Not allowed."})
        return False

    def do_GET(self):
        if self.allowed():
            answers = {"/api/upgrade": upgrade_status, "/api/backup": backup_status}
            self.answer(200, answers.get(self.path, status)())

    def do_POST(self):
        if not self.allowed():
            return
        # The apps' sites share the sign-in cookie's domain: only the
        # dashboard's own page may send the form.
        if self.headers.get("Origin") != ORIGIN \
                or self.headers.get_content_type() != "application/json":
            return self.answer(403, {"message": "Not allowed."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 4096:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/upgrade":
                return self.upgrade(data["release"])
            if self.path == "/api/backup":
                return self.backup()
            account = {key: data[key] for key in ("name", "email", "password")}
            if not all(isinstance(value, str) for value in account.values()):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.answer(400, {"message": "The request is not valid."})
        if os.path.exists(REQUEST) or status().get("state") == "running":
            return self.answer(409, {"message": "Another account is being set up. Try again in a few minutes."})
        write(STATUS + ".web", {"state": "running", "name": account["name"][:31]})
        os.replace(STATUS + ".web", STATUS)
        # The path unit starts the worker when request.json appears.
        write(REQUEST + ".web", account)
        os.replace(REQUEST + ".web", REQUEST)
        return self.answer(202, {"state": "running"})

    def backup(self):
        """Takes nothing from the request: it only asks for the nightly run."""
        if upgrade_status().get("state") == "running" or status().get("state") == "running":
            return self.answer(409, {"message": "Another change is running. Try again in a few minutes."})
        if backup_status()["state"] != "running":
            write(BACKUP, {})
        return self.answer(202, {"state": "running"})

    def upgrade(self, release):
        """Only the release on offer; the worker checks that again."""
        if not release or release != (releases().get("major") or {}).get("tag"):
            return self.answer(409, {"message": "This release is not on offer (any more). Reload the page."})
        if upgrade_status().get("state") == "running" or status().get("state") == "running":
            return self.answer(409, {"message": "Another change is running. Try again in a few minutes."})
        write(UPGRADE + ".web", {"release": release})
        os.replace(UPGRADE + ".web", UPGRADE)
        return self.answer(202, {"state": "running", "step": "prepare", "release": release})

    def log_message(self, format, *args):
        print("%s %s" % (self.command, args[1] if len(args) > 1 else ""), flush=True)


if __name__ == "__main__":
    os.umask(0o007)
    HTTPServer(("0.0.0.0", int(os.environ["ACCOUNTS_PORT"])), Handler).serve_forever()
