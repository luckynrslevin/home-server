#!/usr/bin/env python3
"""Offline test of the encrypted config file. Needs ansible-vault and ruamel.yaml."""
import json
import os
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CONFIG = """# a comment that stays
install_hostname: testhost
platform_services: [caddy, dashboard]
apps: []
smtp_password: "secret {{ not a template }} #1"
"""


def script(*args, ok=True, env=None):
    result = subprocess.run([sys.executable, os.path.join(HERE, args[0]), *args[1:]], capture_output=True, text=True,
                            env={**os.environ, **(env or {})})
    assert (result.returncode == 0) == ok, f"{args}: {result.returncode} {result.stderr}"
    return result


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def read(path):
    with open(path) as handle:
        return handle.read()


with tempfile.TemporaryDirectory() as tmp:
    os.environ["HOME"] = tmp
    os.environ.pop("HOMESERVER_VAULT_PASSWORD_FILE", None)
    path = os.path.join(tmp, "host.yml")
    with open(path, "w") as handle:
        handle.write(CONFIG)
    assert script("config_file.py", "cat", path).stdout == CONFIG

    script("config_file.py", "encrypt", path)
    assert read(path).startswith("$ANSIBLE_VAULT;") and "secret" not in read(path)
    assert mode(path) == 0o600 and mode(path + ".key") == 0o600
    assert script("config_file.py", "cat", path).stdout == CONFIG
    before = read(path)
    script("config_file.py", "encrypt", path)
    assert read(path) == before, "encrypting twice must change nothing"

    # A change keeps comments and encryption.
    script("edit_config.py", path, "set", "home_server_release", "v3.0.0")
    assert read(path).startswith("$ANSIBLE_VAULT;")
    plain = script("config_file.py", "cat", path).stdout
    assert "# a comment that stays" in plain and "home_server_release: v3.0.0" in plain

    inventory = subprocess.run([sys.executable, os.path.join(REPO, "inventory/config.py"), "--list"], check=True,
                               capture_output=True, text=True, env={**os.environ, "HOMESERVER_CONFIG": path}).stdout
    hostvars = json.loads(inventory)["_meta"]["hostvars"]["testhost"]
    assert hostvars["smtp_password"] == {"__ansible_unsafe": "secret {{ not a template }} #1"}

    # Without the right password nothing is read.
    wrong = os.path.join(tmp, "wrong")
    with open(wrong, "w") as handle:
        handle.write("wrong\n")
    script("config_file.py", "cat", path, ok=False, env={"HOMESERVER_VAULT_PASSWORD_FILE": wrong})
    os.unlink(path + ".key")
    assert "no password file" in script("config_file.py", "cat", path, ok=False).stderr
    assert not [name for name in os.listdir(tmp) if name.startswith(".hs-config-")]

print("ok: encrypted config file")
