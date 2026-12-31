#!/usr/bin/env python3
"""Edit a host config file in place, keeping its comments, mode and
encryption.

    edit_config.py <file> set <key> <value>
    edit_config.py <file> remove-service <service> <meta/install.yml> [--purge]
    edit_config.py <file> has-service <service>

remove-service takes the service out of platform_services/apps and clears the
variables the role's on_remove block lists (those paired with a data volume
only with --purge). has-service exits 0 if the service is listed.
"""
import io
import os
import sys

import yaml
from ruamel.yaml import YAML

import config_file

ruamel = YAML(typ="rt")
ruamel.preserve_quotes = True
ruamel.width = 1000


def load(path):
    return ruamel.load(config_file.read(path)) or {}


def save(path, data):
    """An encrypted file stays encrypted."""
    text = io.StringIO()
    ruamel.dump(data, text)
    key = config_file.key_file(path) if config_file.is_encrypted(path) else None
    config_file.write(path, text.getvalue(), key, os.stat(path).st_mode & 0o777)


def main(argv):
    path, command, args = argv[1], argv[2], argv[3:]
    data = load(path)
    if command == "set":
        data[args[0]] = args[1]
    elif command == "has-service":
        return 0 if args[0] in list(data.get("platform_services") or []) + list(data.get("apps") or []) else 1
    elif command == "remove-service":
        service, meta_path, purge = args[0], args[1], "--purge" in args[2:]
        with open(meta_path) as handle:
            on_remove = (yaml.safe_load(handle) or {}).get("on_remove") or {}
        for key in ("platform_services", "apps"):
            if service in (data.get(key) or []):
                data[key].remove(service)
        clear = list(on_remove.get("inventory_vars_to_clear") or [])
        if purge:
            clear += list(on_remove.get("inventory_vars_to_clear_on_purge") or [])
        for key in clear:
            data.pop(key, None)
    else:
        sys.exit(__doc__)
    save(path, data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
