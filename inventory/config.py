#!/usr/bin/env python3
"""Ansible inventory for a host that is described by one config file.

The file is $HOMESERVER_CONFIG, by default ~/.config/homeserver/config.yml
(see scripts/alma10-iso/homeserver-config.sh). Every key except install_*
becomes a host variable, so it overrides the role defaults and group_vars.
The file may be encrypted (scripts/config_file.py).
`homeserver.sh apply` points ansible.cfg at this script.
"""
import getpass
import json
import os
import sys

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import config_file  # noqa: E402

path = os.environ.get("HOMESERVER_CONFIG") or os.path.expanduser("~/.config/homeserver/config.yml")


def unsafe(value):
    """Config values are data: a password containing {{ must not be templated."""
    if isinstance(value, str):
        return {"__ansible_unsafe": value}
    if isinstance(value, list):
        return [unsafe(item) for item in value]
    if isinstance(value, dict):
        return {key: unsafe(item) for key, item in value.items()}
    return value


def inventory():
    try:
        config = yaml.safe_load(config_file.read(path)) or {}
    except (OSError, config_file.ConfigError, yaml.YAMLError) as error:
        sys.exit(f"config inventory: cannot read {path}: {error}")
    host = config.get("install_hostname")
    if not host:
        sys.exit(f"config inventory: install_hostname is missing in {path}")
    hostvars = {
        key: unsafe(value)
        for key, value in config.items()
        if not key.startswith("install_") and value is not None
    }
    hostvars.setdefault("os_base_hostname", host)
    hostvars["ansible_connection"] = "local"
    hostvars["ansible_user"] = getpass.getuser()
    return {"homeservers": {"hosts": [host]}, "_meta": {"hostvars": {host: hostvars}}}


if __name__ == "__main__":
    # Ansible calls --list; with _meta there are no --host calls.
    json.dump({} if "--host" in sys.argv else inventory(), sys.stdout)
