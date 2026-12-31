#!/usr/bin/env python3
"""Check that a host config file has everything its services need.

    python3 scripts/check_config.py <config.yml>

Prints the missing keys (never values) and exits 1 if there are any.
"""
import glob
import os
import re
import sys
from urllib.parse import urlsplit

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config_file  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def external_problems(entries, taken):
    """Links to other devices: they end up in the Caddyfile and on the dashboard."""
    if not isinstance(entries, list):
        return ["external_services (must be a list)"]
    problems = []
    for number, entry in enumerate(entries, 1):
        where = f"external_services, entry {number}"
        if not isinstance(entry, dict):
            problems.append(f"{where}: needs name and url")
            continue
        if not entry.get("name"):
            problems.append(f"{where}: name")
        try:
            url = urlsplit(str(entry.get("url") or ""))
            valid = url.scheme in ("http", "https") and re.fullmatch(
                r"([A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\])(:\d{1,5})?", url.netloc)
        except ValueError:
            valid = False
        if not valid:
            problems.append(f"{where}: url (http:// or https://, without user name)")
        sub = entry.get("subdomain")
        if sub is None:
            continue
        if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", str(sub)):
            problems.append(f"{where}: subdomain (lower case letters, digits, hyphens)")
        elif sub in taken:
            problems.append(f"{where}: subdomain '{sub}' is already in use")
        taken = taken | {sub}
    return problems


def missing(config):
    services = (config.get("platform_services") or []) + (config.get("apps") or [])
    wanted = ["install_hostname", "platform_services", "caddy_domain", "caddy_acme_provider"]
    if config.get("caddy_acme_provider") == "desec":
        wanted.append("caddy_acme_subdomain")
    problems = [key for key in wanted if not config.get(key)]
    if not (config.get("caddy_acme_token") or config.get("caddy_acme_credentials")):
        problems.append("caddy_acme_token")
    if "authelia" in services:
        users = config.get("sso_users")
        if not (isinstance(users, list) and users
                and all(isinstance(u, dict) and u.get("name") and u.get("password") for u in users)):
            problems.append("sso_users (list with name and password)")
        elif not any("admins" in (u.get("groups") or []) for u in users):
            problems.append("sso_users (one account needs groups: [admins])")
    if config.get("caddy_acme_ca") and {"technitium", "authelia"} <= set(services) \
            and "BEGIN CERTIFICATE" not in str(config.get("caddy_acme_ca_roots") or ""):
        problems.append("caddy_acme_ca_roots (root certificates of the CA in caddy_acme_ca)")
    for service in ("caddy", "dashboard"):
        if service not in services:
            problems.append(f"platform_services: {service}")
    known = set()
    taken = set()
    for path in glob.glob(os.path.join(REPO, "roles", "*", "*", "meta", "install.yml")):
        name = path.split(os.sep)[-3]
        known.add(name)
        if name in services:
            with open(path) as handle:
                meta = yaml.safe_load(handle) or {}
            routes = (meta.get("side_effects") or {}).get("caddy_reverse_proxy_services") or []
            taken |= {route["subdomain"] for route in routes}
            problems += [
                var["name"]
                for var in meta.get("inventory_vars") or []
                if var.get("type") in ("secret", "secret_prompt", "config") and not config.get(var["name"])
            ]
    for service in services:
        if service not in known and not os.path.isdir(os.path.join(REPO, "roles", "platform", service)):
            problems.append(f"unknown service: {service}")
    return problems + external_problems(config.get("external_services") or [], taken)


if __name__ == "__main__":
    try:
        found = missing(yaml.safe_load(config_file.read(sys.argv[1])) or {})
    except config_file.ConfigError as error:
        sys.exit(f"  {error}")
    for key in found:
        print(f"  missing or invalid: {key}", file=sys.stderr)
    sys.exit(1 if found else 0)
