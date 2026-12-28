#!/usr/bin/env python3
"""Checks for the account rules, the dashboard's form service and its worker.

    python3 scripts/test_accounts.py      (needs PyYAML + ruamel.yaml)
"""
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from accounts import problem  # noqa: E402

CONFIG = {"caddy_domain": "home.example.com", "sso_users": [
    {"name": "admin", "password": "x" * 8, "email": "a@example.com", "groups": ["admins"]},
    {"name": "user", "password": "x" * 8, "groups": ["users"]}]}
GOOD = {"name": "anna", "email": "anna@example.com", "password": "long enough {{ 1 }}"}

assert problem(GOOD, CONFIG) is None
for change, word in (
        ({"name": "Anna"}, "name"), ({"name": ""}, "name"), ({"name": "a\nb"}, "name"), ({"name": "../x"}, "name"),
        ({"name": "admin"}, "exists"), ({"name": "ncadmin"}, "app"), ({"name": "jellyfinadmin"}, "app"),
        ({"email": "nope"}, "e-mail"), ({"email": "A@example.com"}, "another"),
        ({"email": "user@home.example.com"}, "another"), ({"email": "admin@home.example.com"}, "Immich"),
        ({"password": "short"}, "password"), ({"password": "line\nbreak here"}, "password")):
    found = problem({**GOOD, **change}, CONFIG)
    assert found and word in found, (change, found)

with tempfile.TemporaryDirectory() as tmp:
    spool, home = os.path.join(tmp, "spool"), os.path.join(tmp, "home")
    os.makedirs(spool)
    os.makedirs(os.path.join(home, ".local/bin"))
    config = os.path.join(tmp, "config.yml")
    with open(config, "w") as handle:
        handle.write("# keep me\n" + yaml.safe_dump(CONFIG))
    os.chmod(config, 0o600)
    with open(os.path.join(tmp, "token"), "w") as handle:
        handle.write("secret")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "HOME": home, "HOMESERVER_CONFIG": config, "ACCOUNTS_SPOOL": spool, "ACCOUNTS_PORT": str(port),
           "ACCOUNTS_ORIGIN": "https://home.example.com", "CREDENTIALS_DIRECTORY": tmp}

    def ansible(code):
        path = os.path.join(home, ".local/bin/ansible-playbook")
        with open(path, "w") as handle:
            handle.write(f"#!/bin/sh\nexit {code}\n")
        os.chmod(path, 0o755)

    def worker(*args):
        subprocess.run([sys.executable, os.path.join(HERE, "accounts_worker.py"), *args], env=env, check=True)
        with open(os.path.join(spool, "status.json")) as handle:
            return json.load(handle)

    def names():
        with open(config) as handle:
            return [u["name"] for u in yaml.safe_load(handle)["sso_users"]]

    def call(method="POST", body=GOOD, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        sent = {"X-Accounts-Token": "secret", "Origin": "https://home.example.com",
                "Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        connection.request(method, "/api/accounts", json.dumps(body) if method == "POST" else None, sent)
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())

    server = subprocess.Popen(
        [sys.executable, "-I", os.path.join(HERE, "../roles/platform/dashboard/files/home-server-accounts.py")],
        env=env, stdout=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                assert call("GET") == (200, {"state": "idle"})
                break
            except ConnectionRefusedError:
                time.sleep(0.1)
        assert call("GET", X_Accounts_Token="wrong")[0] == 403
        assert call(X_Accounts_Token="")[0] == 403
        assert call(Origin="https://cloud.home.example.com")[0] == 403
        assert call(Content_Type="text/plain")[0] == 403
        assert call(body={"name": "x"})[0] == 400
        assert call(body={**GOOD, "name": ["x"]})[0] == 400
        assert not os.path.exists(os.path.join(spool, "request.json"))

        # Extra fields such as groups never reach the config file.
        ansible(0)
        assert call(body={**GOOD, "groups": ["admins"]})[0] == 202
        assert call()[0] == 409, "one at a time"
        assert worker()["state"] == "done"
        assert not os.path.exists(os.path.join(spool, "request.json")), "the password must not stay"
        with open(config) as handle:
            text = handle.read()
        assert text.startswith("# keep me") and os.stat(config).st_mode & 0o777 == 0o600
        assert yaml.safe_load(text)["sso_users"][-1] == {**GOOD, "groups": ["users"]}

        assert call()[0] == 202
        result = worker()
        assert result["state"] == "failed" and "Nothing was changed" in result["message"], result
        assert names() == ["admin", "user", "anna"]

        ansible(1)
        assert call(body={**GOOD, "name": "ben", "email": "ben@example.com"})[0] == 202
        assert worker()["state"] == "failed" and names()[-1] == "ben"

        assert call(body={**GOOD, "name": "eva"})[0] == 202
        assert worker("finish")["state"] == "failed", "a run that was cut off must not stay 'running'"
    finally:
        server.terminate()
        server.wait()
print("OK: account rules, form service and worker")
