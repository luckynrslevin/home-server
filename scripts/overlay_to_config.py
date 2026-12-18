#!/usr/bin/env python3
"""Convert a host of the old private overlay into the one-file config.

  overlay_to_config.py convert <overlay-inventory-dir> <host> -o <config.yml>
  overlay_to_config.py check   <overlay-inventory-dir> <host> <config.yml>

<overlay-inventory-dir> holds hosts.yml and host_vars/<host>/ (the overlay's
"inventory" directory). Vault-encrypted values are read with the vault
password file (--vault-password-file, default: vault.pw next to the
inventory directory, then ~/.vaultpw).

`convert` merges the host_vars files like Ansible does, writes ONE file
(mode 600, existing file is not overwritten without --force) and prints only
key names, never values. `check` asks Ansible for the values it sees for the
old inventory and for the new config and lists every difference by key name.
Both need ansible on the machine.

Dropped on purpose: connection settings (ansible_*), `deploy_services`
(derived), keys of services that no longer exist (Ente, snapshot trigger of
the old NAS backup) and services without a role in this checkout.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

import yaml

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ROLES = os.path.join(REPO, "roles")
# Keys of removed features, and the service accounts / routes they had.
OBSOLETE_KEY = re.compile(r"^(ente|entephoto|entrega)(_|$)|^backup_nas_snapshot_|^backup_verify_snapshot")
OBSOLETE_NAMES = {"ente", "entephoto", "entrega"}
DROP_KEYS = {"deploy_services", "my_linux_users", "caddy_reverse_proxy_services"}


def vault_loader(password_file):
    from ansible.parsing.dataloader import DataLoader
    from ansible.parsing.vault import VaultSecret

    loader = DataLoader()
    if password_file and os.path.exists(password_file):
        with open(password_file, "rb") as handle:
            loader.set_vault_secrets([("default", VaultSecret(handle.read().strip()))])
    return loader


def plain(value):
    """Ansible's vault / unsafe string types -> builtin types."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return str(value)


def host_vars(loader, inventory_dir, host):
    """All files below host_vars/<host>/ (or host_vars/<host>.yml), sorted, later wins per key."""
    base = os.path.join(inventory_dir, "host_vars")
    paths = []
    for candidate in (os.path.join(base, host), os.path.join(base, host + ".yml")):
        if os.path.isdir(candidate):
            paths += sorted(p for p in glob.glob(os.path.join(candidate, "**", "*"), recursive=True)
                            if os.path.isfile(p) and p.endswith((".yml", ".yaml")))
        elif os.path.isfile(candidate):
            paths.append(candidate)
    if not paths:
        sys.exit(f"no host_vars for '{host}' below {base}")
    merged = {}
    for path in paths:
        merged.update(plain(loader.load_from_file(path) or {}))
    return merged


def role_defaults():
    merged = {}
    for path in sorted(glob.glob(os.path.join(ROLES, "*", "*", "defaults", "main.yml"))):
        with open(path) as handle:
            merged.update(yaml.safe_load(handle) or {})
    return merged


def role_names():
    return {os.path.basename(path) for path in glob.glob(os.path.join(ROLES, "*", "*")) if os.path.isdir(path)}


def split_services(old):
    """(platform_services, apps) from the old host_vars, whichever form they use."""
    if "platform_services" in old or "apps" in old:
        return list(old.get("platform_services") or []), list(old.get("apps") or [])
    platform = {os.path.basename(p) for p in glob.glob(os.path.join(ROLES, "platform", "*"))}
    deploy = list(old.get("deploy_services") or [])
    return [s for s in deploy if s in platform], [s for s in deploy if s not in platform]


def render(loader, value, variables):
    from ansible.template import Templar

    return plain(Templar(loader=loader, variables=variables).template(value))


def load_derive():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "service_defaults", os.path.join(REPO, "playbooks", "lookup_plugins", "service_defaults.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def convert(args):
    loader = vault_loader(args.vault_password_file)
    old = host_vars(loader, args.inventory_dir, args.host)
    known = role_names()
    platform, apps = split_services(old)
    unknown = [s for s in platform + apps if s not in known]
    platform = [s for s in platform if s in known]
    apps = [s for s in apps if s in known]
    selected = platform + apps

    config = {"install_hostname": plain(old.get("os_base_hostname") or args.host)}
    # os_base_hostname is derived from install_hostname; keep it only if it differs.
    skipped = []
    scope = {**role_defaults(), **old, "inventory_hostname": args.host}
    unresolved = []
    for key, value in old.items():
        if key in DROP_KEYS or key.startswith("ansible_") or key in ("platform_services", "apps"):
            continue
        if key == "os_base_hostname" and value == config["install_hostname"]:
            continue
        if OBSOLETE_KEY.match(key):
            skipped.append(key)
            continue
        if isinstance(value, (str, list, dict)) and "{{" in json.dumps(value):
            try:
                value = render(loader, value, scope)
            except Exception:  # keep the literal text; `check` reports the difference
                unresolved.append(key)
        config[key] = value
    config["platform_services"] = platform
    config["apps"] = apps

    # Accounts and routes come from the roles; keep only what differs (UIDs, extras).
    derive = load_derive()
    users = {n: p for n, p in (old.get("my_linux_users") or {}).items() if n not in OBSOLETE_NAMES}
    wanted = derive.linux_users(selected)
    users_override = {n: p for n, p in users.items() if wanted.get(n) != p}
    if users_override:
        config["my_linux_users_override"] = users_override
    routes = [r for r in (old.get("caddy_reverse_proxy_services") or []) if r.get("subdomain") not in OBSOLETE_NAMES]
    wanted_routes = {r["subdomain"]: r for r in derive.proxy_routes(selected)}
    routes_override = [r for r in routes if wanted_routes.get(r["subdomain"]) != r]
    if routes_override:
        config["caddy_reverse_proxy_services_override"] = routes_override

    if os.path.exists(args.output) and not args.force:
        sys.exit(f"{args.output} exists; use --force to overwrite")
    header = ("# Converted from the private overlay by scripts/overlay_to_config.py.\n"
              "# Holds secrets in plain text: keep it at mode 600, the password manager copy is the master.\n"
              "# Add the install_* keys (user, ssh key, disk, ...) only if this file is also used to build an installer ISO.\n")
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(header)
        yaml.safe_dump(config, handle, sort_keys=False, allow_unicode=True, width=1000)
    os.chmod(args.output, 0o600)

    print(f"written {args.output} (mode 600): {len(config)} keys")
    print("services:", ", ".join(selected))
    for label, names in (("dropped, service has no role here", unknown), ("dropped, obsolete keys", skipped),
                         ("template could not be resolved, kept as text", unresolved),
                         ("my_linux_users_override entries", sorted(users_override)),
                         ("caddy_reverse_proxy_services_override entries", [r["subdomain"] for r in routes_override])):
        if names:
            print(f"{label}: {', '.join(names)}")
    print(f"home_server_release in the file: {config.get('home_server_release', '(none)')} "
          "-- it must be a release that has inventory/config.py")
    print(f"next: {os.path.basename(sys.argv[0])} check {args.inventory_dir} {args.host} {args.output}")


def empty_cfg():
    """Ansible must not pick up an ansible.cfg of the current directory."""
    path = tempfile.mktemp(suffix=".cfg")
    open(path, "w").write("[defaults]\n")
    return path


def seen_by_ansible(inventory, host, keys, password_file, extra=()):
    """Templated values Ansible has for `keys` on `host`: {key: value | None if undefined}."""
    out = tempfile.mktemp(suffix=".json")
    play = tempfile.mktemp(suffix=".yml")
    with open(play, "w") as handle:
        handle.write("""- hosts: all
  gather_facts: false
  tasks:
    - ansible.builtin.set_fact:
        _probe: "{{ _probe | default({}) | combine({item: lookup('vars', item, default='__undefined__')}) }}"
      loop: "{{ probe_keys }}"
      no_log: true
    - ansible.builtin.copy:
        dest: "{{ probe_out }}"
        content: "{{ _probe | to_nice_json }}"
        mode: "0600"
      delegate_to: localhost
      no_log: true
""")
    cmd = ["ansible-playbook", "-i", inventory, play, "--limit", host, "-e", "ansible_connection=local",
           "-e", json.dumps({"probe_keys": keys, "probe_out": out})]
    if password_file and os.path.exists(password_file):
        cmd += ["--vault-password-file", password_file]
    env = {**os.environ, "ANSIBLE_ROLES_PATH": ":".join([os.path.join(ROLES, "platform"), os.path.join(ROLES, "apps")]),
           "ANSIBLE_LOOKUP_PLUGINS": os.path.join(REPO, "playbooks", "lookup_plugins"),
           "ANSIBLE_INVENTORY_UNPARSED_FAILED": "True", "ANSIBLE_CONFIG": empty_cfg(),
           "ANSIBLE_LOCALHOST_WARNING": "False", "ANSIBLE_INVENTORY_UNPARSED_WARNING": "False"}
    result = subprocess.run(cmd + list(extra), capture_output=True, text=True, env=env)
    if result.returncode:
        sys.exit("ansible failed:\n" + "\n".join(result.stdout.splitlines()[-15:] + result.stderr.splitlines()[-5:]))
    with open(out) as handle:
        data = json.load(handle)
    os.unlink(out)
    os.unlink(play)
    return {k: (None if v == "__undefined__" else v) for k, v in data.items()}


def normalise(value):
    if isinstance(value, list) and value and all(isinstance(v, dict) and "subdomain" in v for v in value):
        return sorted(value, key=lambda v: v["subdomain"])
    return value


def check(args):
    new = yaml.safe_load(open(args.config))
    host = new["install_hostname"]
    old_dir = os.path.abspath(args.inventory_dir)
    loader = vault_loader(args.vault_password_file)
    old_keys = set(host_vars(loader, old_dir, args.host)) - {"deploy_services"}
    keys = sorted((set(new) | old_keys) - {"install_hostname"} - {k for k in old_keys if k.startswith("ansible_")}
                  | {"deploy_services", "my_linux_users", "caddy_reverse_proxy_services", "os_base_hostname"})
    keys = [k for k in keys if not k.startswith("install_") and not OBSOLETE_KEY.match(k)
            and not k.endswith("_override")]

    # old: the overlay inventory with the shared group_vars of this checkout
    old_inv = tempfile.mkdtemp()
    os.symlink(os.path.join(old_dir, "hosts.yml"), os.path.join(old_inv, "hosts.yml"))
    os.symlink(os.path.join(old_dir, "host_vars"), os.path.join(old_inv, "host_vars"))
    os.symlink(os.path.join(REPO, "inventory", "group_vars"), os.path.join(old_inv, "group_vars"))
    before = seen_by_ansible(os.path.join(old_inv, "hosts.yml"), args.host, keys, args.vault_password_file)
    after = seen_by_ansible(os.path.join(REPO, "inventory", "config.py"), host, keys, None,
                            extra=())  # config.py reads $HOMESERVER_CONFIG, set below
    return before, after


def check_main(args):
    os.environ["HOMESERVER_CONFIG"] = os.path.abspath(args.config)
    before, after = check(args)
    different, only_old, only_new = [], [], []
    for key in sorted(set(before) | set(after)):
        a, b = normalise(before.get(key)), normalise(after.get(key))
        if key in ("my_linux_users",) and isinstance(a, dict):
            a = {n: p for n, p in a.items() if n not in OBSOLETE_NAMES}
        if key in ("apps", "platform_services", "deploy_services") and isinstance(a, list):
            a = [name for name in a if name in role_names()]
        if key == "caddy_reverse_proxy_services" and isinstance(a, list):
            a = [r for r in a if r.get("subdomain") not in OBSOLETE_NAMES]
        if a == b:
            continue
        (only_old if b is None else only_new if a is None else different).append(key)
    compared = len(set(before) | set(after))
    print(f"compared {compared} keys")
    for label, names in (("different value", different), ("only in the old inventory", only_old),
                         ("only in the new config", only_new)):
        if names:
            print(f"{label}: {', '.join(names)}")
    if not (different or only_old or only_new):
        print("OK: Ansible sees the same values before and after")
        return 0
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("convert", "check"):
        p = sub.add_parser(name)
        p.add_argument("inventory_dir")
        p.add_argument("host")
        p.add_argument("--vault-password-file")
    sub.choices["convert"].add_argument("-o", "--output", required=True)
    sub.choices["convert"].add_argument("--force", action="store_true")
    sub.choices["check"].add_argument("config")
    args = parser.parse_args()
    if not args.vault_password_file:
        for candidate in (os.path.join(args.inventory_dir, "..", "vault.pw"), os.path.expanduser("~/.vaultpw")):
            if os.path.exists(candidate):
                args.vault_password_file = os.path.abspath(candidate)
                break
    if args.command == "convert":
        convert(args)
    else:
        sys.exit(check_main(args))


if __name__ == "__main__":
    main()
