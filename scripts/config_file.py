#!/usr/bin/env python3
"""The host config file: encrypted with ansible-vault, or plain.

    config_file.py cat <file>        print the content
    config_file.py encrypt <file>    encrypt in place; creates <file>.key if needed

The password of <file> is read from $HOMESERVER_VAULT_PASSWORD_FILE, else from
<file>.key, else from ~/.config/homeserver/config.yml.key.
"""
import os
import secrets
import shutil
import subprocess
import sys
import tempfile

HEADER = b"$ANSIBLE_VAULT;"


class ConfigError(Exception):
    pass


def is_encrypted(path):
    with open(path, "rb") as handle:
        return handle.read(len(HEADER)) == HEADER


def key_file(path):
    """The password file for <path>, or None."""
    candidates = (os.environ.get("HOMESERVER_VAULT_PASSWORD_FILE"), path + ".key",
                  os.path.expanduser("~/.config/homeserver/config.yml.key"))
    return next((os.path.abspath(c) for c in candidates if c and os.path.isfile(c)), None)


def new_key(path):
    """A random password for <path>, unless it has one."""
    found = key_file(path)
    if found:
        return found
    key = os.path.abspath(path) + ".key"
    with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write(secrets.token_urlsafe(32) + "\n")
    return key


def vault(*args, **kwargs):
    # systemd services do not have pipx's folder on PATH.
    tool = shutil.which("ansible-vault") or os.path.expanduser("~/.local/bin/ansible-vault")
    if not os.access(tool, os.X_OK):
        raise ConfigError("ansible-vault is missing (Debian/Mint: sudo apt install ansible-core)")
    result = subprocess.run([tool, *args], capture_output=True, cwd="/", **kwargs)
    if result.returncode:
        raise ConfigError(result.stderr.decode(errors="replace").strip())
    return result.stdout


def read(path):
    """The content of the file as text."""
    path = os.path.abspath(path)
    if not is_encrypted(path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    key = key_file(path)
    if not key:
        raise ConfigError(f"{path} is encrypted and there is no password file ({path}.key)")
    return vault("decrypt", "--vault-password-file", key, "--output", "-", path).decode("utf-8")


def write(path, text, key=None, mode=0o600):
    """Replace the file in one step; with a password file, encrypted."""
    path = os.path.abspath(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".hs-config-")
    try:
        with os.fdopen(fd, "wb") as handle:
            data = text.encode("utf-8")
            if key:
                data = vault("encrypt", "--vault-password-file", os.path.abspath(key), "--output", "-",
                             input=data)
            handle.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv):
    if len(argv) != 3 or argv[1] not in ("cat", "encrypt"):
        sys.exit(__doc__)
    command, path = argv[1], argv[2]
    try:
        if command == "cat":
            sys.stdout.write(read(path))
        elif not is_encrypted(path):
            write(path, read(path), new_key(path))
    except (OSError, ConfigError) as error:
        sys.exit(f"ERROR: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
