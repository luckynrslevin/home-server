#!/usr/bin/env python3
"""Checks for scripts/releases.py, the dashboard's part of it and the backup's.

    python3 scripts/test_releases.py      (needs PyYAML; no network, no root)
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROLES = os.path.join(os.path.dirname(HERE), "roles", "platform")
sys.path.insert(0, HERE)


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


with tempfile.TemporaryDirectory() as tmp:
    path = lambda *names: os.path.join(tmp, *names)  # noqa: E731
    for folder in ("state", "spool", "bin", "repo/scripts"):
        os.makedirs(path(folder))
    os.environ.update(HOME=tmp, HOMESERVER_CONFIG=path("config.yml"), RELEASES_STATE=path("state"),
                      ACCOUNTS_SPOOL=path("spool"), PATH=path("bin") + ":" + os.environ["PATH"])
    import releases as rel

    def write(name, text, mode=0o644):
        with open(path(name), "w") as handle:
            handle.write(text)
        os.chmod(path(name), mode)

    def github(*tags, **extra):
        write("releases.json", json.dumps([{"tag_name": t, "html_url": f"https://example.com/{t}", **extra} for t in tags]))

    def configure(release, more=""):
        write("config.yml", f"home_server_release: {release}\nhome_server_releases_url: file://{path('releases.json')}\n"
                            f"platform_services: [backup]\n{more}")

    # Stand-ins: they note their call; a file fail-<word> makes them fail.
    write("bin/sudo", f'#!/bin/bash\necho "$*" >>{tmp}/calls\n'
                      f'[[ "$*" == *backup.service && -e {tmp}/fail-backup ]] && exit 1\nexit 0\n', 0o755)
    write("bin/pgrep", "#!/bin/bash\nexit 1\n", 0o755)
    write("repo/homeserver.sh", f'echo "$*" >>{tmp}/calls\n[[ -e {tmp}/fail-apply ]] && exit 1\n'
                                f'sed -i "s/^home_server_release:.*/home_server_release: $3/" {tmp}/config.yml\n')
    rel.REPO = path("repo")
    mails = []
    rel.mail = lambda tag, text: mails.append((tag, text))

    def calls():
        try:
            with open(path("calls")) as handle:
                return [line.strip() for line in handle if "dashboard" not in line]
        finally:
            write("calls", "")

    write("calls", "")
    BACKUP, KEEP = "systemctl start home-server-backup.service", "/usr/local/bin/home-server-backup keep "

    # --- Which release is offered ---
    def offered(current, *tags):
        return tuple(o and o["tag"] for o in rel.offers(current, [{"tag": t} for t in tags]))
    assert offered("v3.0.0", "v2.9.0", "v3.0.0") == (None, None)
    assert offered("v3.0.0", "v3.0.1", "v3.10.0", "v3.9.0") == ("v3.10.0", None)
    assert offered("v3.0.0", "v5.0.0", "v4.0.0", "v4.1.0", "v3.1.0") == ("v3.1.0", "v4.1.0"), "one major at a time"
    assert rel.number("main") is None and rel.number("v4.0.0-rc1") is None and rel.number("v4.0.0\n") is None
    github("v4.0.0", draft=True)
    assert rel.published(f"file://{path('releases.json')}") == []
    github("v4.0.0", prerelease=True)
    assert rel.published(f"file://{path('releases.json')}") == []

    # --- A branch is left alone ---
    github("v3.1.0", "v4.0.0")
    configure("main")
    assert rel.run() == 0 and calls() == [] and rel.load()["major"] is None

    # --- At night: backup, then the minor release; the major one is only offered ---
    configure("v3.0.0")
    assert rel.run() == 0 and calls() == [BACKUP, "apply -r v3.1.0"]
    state = rel.load()
    assert state["run"]["state"] == "done" and state["current"] == "v3.1.0"
    assert state["minor"] is None and state["major"]["tag"] == "v4.0.0"
    assert rel.run() == 0 and calls() == [], "nothing left to do"

    # --- Switched off ---
    configure("v3.0.0", "home_server_auto_upgrade: false\n")
    assert rel.run() == 0 and calls() == []

    # --- The backup fails: nothing is installed, the next night tries again ---
    configure("v3.0.0")
    write("fail-backup", "")
    assert rel.run() == 1 and calls() == [BACKUP] and len(mails) == 1
    assert rel.load()["run"]["state"] == "failed" and rel.load()["failed"] == []
    os.unlink(path("fail-backup"))

    # --- The release fails: one mail, not again every night, but the next release ---
    write("fail-apply", "")
    assert rel.run() == 1 and calls() == [BACKUP, "apply -r v3.1.0"] and len(mails) == 2
    assert rel.run() == 0 and calls() == [] and len(mails) == 2
    os.unlink(path("fail-apply"))
    github("v3.1.0", "v3.1.1", "v4.0.0")
    assert rel.run() == 0 and calls() == [BACKUP, "apply -r v3.1.1"] and rel.load()["failed"] == []

    # --- No network: the last result stays, nothing is installed ---
    os.unlink(path("releases.json"))
    assert rel.run() == 0 and calls() == []
    assert rel.load()["error"] and rel.load()["major"]["tag"] == "v4.0.0"
    github("v3.1.1", "v4.0.0")

    # --- Without a backup service ---
    write("config.yml", f"home_server_release: v3.0.0\nhome_server_releases_url: file://{path('releases.json')}\n")
    assert rel.run() == 1 and calls() == []
    configure("v3.1.1")
    rel.check()

    # --- The dashboard: only the release on offer, for admins ---
    write("token", "secret")
    os.environ.update(CREDENTIALS_DIRECTORY=tmp, ACCOUNTS_ORIGIN="https://home.example.com",
                      RELEASES_STATE=path("state/state.json"))
    web = module(os.path.join(ROLES, "dashboard/files/home-server-accounts.py"), "web")
    server = HTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(body=None, token="secret", origin="https://home.example.com"):
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/upgrade", data=body and json.dumps(body).encode(),
            headers={"X-Accounts-Token": token, "Origin": origin, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)
    assert ask({"release": "v4.0.0"}, token="wrong")[0] == 403
    assert ask({"release": "v4.0.0"}, origin="https://evil.example.com")[0] == 403
    for wrong in ("v3.1.1", "main", "", None, ["v4.0.0"], "v4.0.0; reboot"):
        assert ask({"release": wrong})[0] == 409, wrong
    assert ask({})[0] == 400
    assert not os.path.exists(path("spool/upgrade.json"))
    assert ask({"release": "v4.0.0"})[0] == 202
    assert ask()[1]["state"] == "running" and ask({"release": "v4.0.0"})[0] == 409
    assert rel.run() == 0 and calls() == [BACKUP, KEEP + "v4.0.0", "apply -r v4.0.0"]
    assert ask()[1]["state"] == "done" and not os.path.exists(path("spool/upgrade.json"))
    server.shutdown()

    # --- The worker does not trust the request ---
    for request in ('{"release": "main"}', '{"release": "v4.0.0"}', "nonsense", "[]"):
        write("spool/upgrade.json", request)
        assert rel.run() == 1 and calls() == [], request
        assert not os.path.exists(path("spool/upgrade.json")) and rel.load()["run"]["state"] == "failed"

    # --- Interrupted; and only one at a time ---
    configure("v3.1.1")
    rel.check()
    rel.update(run={"state": "running", "release": "v3.2.0"}, failed=[])
    with rel.only_one() as free:
        assert free
        child = subprocess.run([sys.executable, "-c", "import releases as r\nr.STATE_DIR=%r\nr.STATE=r.STATE_DIR+'/state.json'\n"
                                "r.finish()\nwith r.only_one() as f: print(f)" % path("state")],
                               cwd=HERE, stdout=subprocess.PIPE, text=True, check=True)
        assert child.stdout.strip() == "False" and rel.load()["run"]["state"] == "running"
    mails.clear()
    rel.finish()
    assert rel.load()["run"]["state"] == "failed" and rel.load()["failed"] == ["v3.2.0"] and len(mails) == 1
    rel.finish()
    assert len(mails) == 1, "reported once"
    rel.check()
    assert rel.load()["run"]["state"] == "failed", "stays until it is repaired"
    configure("v3.2.0")
    rel.check()
    assert rel.load()["run"] is None and rel.load()["failed"] == []

# --- The pages ---
dash = module(os.path.join(ROLES, "dashboard/files/home-server-dashboard.py"), "dash")
offer = {"major": {"tag": "v4.0.0", "url": "https://example.com/v4"}}
user, admin, plain = (dash.render_release(offer, *a) for a in ((False,), (True, True), (True, False)))
assert "v4.0.0" in user and "<button" not in user and "administrator" in user
assert "<button" in admin and "https://example.com/v4" in admin
assert "<button" not in plain and "upgrade --major" in plain
assert dash.render_release({}, True, True) == "" == dash.render_release({"major": None, "run": {"state": "done"}}, True)
failed = {"run": {"state": "failed", "release": "v3.1.0", "message": "<b>x"}}
assert "&lt;b&gt;x" in dash.render_release(failed, True) and dash.render_release(failed, False) == ""
assert dash.render_release({"major": {"tag": "v4<script>", "url": "javascript:x"}}, True, True) == ""

# --- The backup: only data of the same major release, and the marks ---
bak = module(os.path.join(ROLES, "backup/files/home-server-backup.py"), "bak")
backup = bak.Backup({"apps": [{"_role_name": "app"}]})
SNAPSHOTS = [{"id": i, "time": f"2026-12-0{n}T02:00:00", "tags": ["app", *tags]} for n, (i, tags) in enumerate(
    (("a", []), ("b", ["before-v3.0.0"]), ("c", []), ("d", [])), 1)]
RELEASES = {"a": None, "b": "v2.9.0", "c": "v3.4.0", "d": "v4.0.0"}
backup.repository_exists = lambda: True
backup.snapshots = lambda app: SNAPSHOTS
backup.meta = lambda i, app: {"images": [], **({"release": RELEASES[i]} if RELEASES[i] else {})}
found = lambda **k: backup.find(["app"], k.get("date"), k.get("release"))["app"]["id"]  # noqa: E731
assert found() == "d" == found(release="main") == found(release="v4.2.0")
assert found(release="v3.4.0") == "c" and found(release="v3.4.0", date="2026-12-01") == "a", "no release noted: fits"
RELEASES["a"] = "v2.0.0"
try:
    found(release="v5.0.0")
except bak.BackupError as error:
    assert "v4.0.0" in str(error) and "first" in str(error)
else:
    raise AssertionError("backups of another major release must not be used")
done = []
backup.restic = lambda *argv, **_: done.append(argv)
backup.keep("v5.0.0")
assert done == [("tag", "-q", "--remove=before-v3.0.0", "b"), ("tag", "-q", "--add=before-v5.0.0", "d")], done
print("OK: releases")
