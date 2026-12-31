#!/usr/bin/env python3
"""Offline test of what the dashboard shows about backups, and of its button."""
import contextlib
import importlib.util
import json
import os
import shutil
import tempfile
import threading
import urllib.error
import urllib.request

ROLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "roles", "platform")


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROLES, path))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


with tempfile.TemporaryDirectory() as tmp:
    # --- The backup program writes what happened ---
    bak = module("backup/files/home-server-backup.py", "bak")
    bak.STATUS = os.path.join(tmp, "status.json")
    bak.LOG = os.path.join(tmp, "backup.log")
    bak.MOUNT = tmp
    bak.log = lambda text: None
    bak.os.chmod = lambda *args: None
    broken = set()

    def run():
        backup = bak.Backup({"apps": [{"_role_name": "immich"}, {"_role_name": "authelia"}], "host": "h"})
        backup.share = contextlib.nullcontext
        backup.repository_exists = lambda: True
        backup.restic = lambda *args, **options: None
        backup.clean_up = backup.mail = lambda: None

        def back_up(app):
            if app["_role_name"] in broken:
                raise bak.BackupError("disk <full>")
        backup.back_up = back_up
        backup.snapshots = lambda app: [{"time": f"2026-12-0{day}T02:00:11.5+01:00",
                                         "summary": {"total_bytes_processed": 2048}} for day in range(1, 1 + days)]
        backup.run()
        with open(bak.STATUS) as handle:
            return json.load(handle)

    days = 1
    status = run()
    assert not status["running"] and status["errors"] == [] and status["total"] > 0
    first = {"time": "2026-12-01T02:00:11.5+01:00", "size": 2048}
    assert status["apps"]["immich"] == {"ok": True, "snapshots": 1, "kept": [first], "last_success": first}

    # A failed run keeps the time of the last one that succeeded.
    broken.add("immich")
    days = 2
    status = run()
    assert status["apps"]["immich"]["ok"] is False and "disk <full>" in status["errors"][0]
    assert status["apps"]["immich"]["last_success"]["time"].startswith("2026-12-01")
    assert status["apps"]["authelia"]["last_success"]["time"].startswith("2026-12-02")

    # --- The page ---
    dash = module("dashboard/files/home-server-dashboard.py", "dash")
    assert dash.get_last_backup("immich", status) == "2026-12-01 02:00"
    assert dash.get_last_backup("syncthing", status) is None
    page = dash.render_backup(status, {"immich": "Immich"}, button=True)
    assert "Failed" in page and "disk &lt;full&gt;" in page and "last run failed" in page and "2.0 KB" in page
    assert "<summary>2</summary><ul><li>2026-12-02 02:00 · 2.0 KB</li><li>2026-12-01" in page, "newest first"
    assert 'id="backup-now"' in page and "free on the storage" in page
    assert "homeserver.sh backup" in dash.render_backup(status, {}) and 'id="backup-now"' not in dash.render_backup({}, {})
    assert ">Caddy<" in dash.render_backup({"apps": {"caddy": {}}}, {"caddy": "caddy"})
    asked = []
    dash.run_cmd = lambda cmd, **_: asked.append(cmd) or "Fri 2027-01-01 02:00:00 CET"
    assert dash.get_timer_next_run(None, "home-server-backup.timer", rootful=True) == "2027-01-01 02:00"
    assert "--user" not in asked[0], "the system's timer"
    assert "No backup has run yet" in dash.render_backup({}, {})
    assert "Interrupted" in dash.render_backup({**status, "running": True}, {}, active=False)
    assert "is running" in dash.render_backup({**status, "running": True}, {}, active=True)

    # --- The button: only a request of the dashboard itself, and only once ---
    spool = os.path.join(tmp, "spool")
    os.mkdir(spool)
    os.environ.update(ACCOUNTS_SPOOL=spool, BACKUP_STATUS=bak.STATUS, ACCOUNTS_ORIGIN="https://home.example.com",
                      CREDENTIALS_DIRECTORY=tmp, RELEASES_STATE=os.path.join(tmp, "releases.json"))
    with open(os.path.join(tmp, "token"), "w") as handle:
        handle.write("secret")
    web = module("dashboard/files/home-server-accounts.py", "web")
    web.backup_active = lambda: False
    server = web.HTTPServer(("127.0.0.1", 0), web.Handler)
    web.Handler.log_message = lambda *args: None
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(body=None, token="secret", origin="https://home.example.com"):
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/backup", data=body,
            headers={"X-Accounts-Token": token, "Origin": origin, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    wanted = os.path.join(spool, "backup.json")
    assert ask()[1] == {"state": "idle"}
    assert ask(b"{}", token="x")[0] == 403 and ask(b"{}", origin="https://photos.home.example.com")[0] == 403
    assert not os.path.exists(wanted)
    assert ask(b"{}")[0] == 202 and os.path.exists(wanted)
    assert ask()[1]["state"] == "running" and ask(b"{}")[0] == 202
    os.unlink(wanted)
    with open(web.STATUS, "w") as handle:
        json.dump({"state": "running"}, handle)
    assert ask(b"{}")[0] == 409 and not os.path.exists(wanted)
    server.shutdown()
    shutil.rmtree(spool)

print("ok: backup status and button")
