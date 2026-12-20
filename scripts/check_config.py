#!/usr/bin/env python3
"""Check that a host config file has everything its services need.

    python3 scripts/check_config.py <config.yml>

Prints the missing keys (never values) and exits 1 if there are any.
"""
import glob
import os
import sys

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    for service in ("caddy", "dashboard"):
        if service not in services:
            problems.append(f"platform_services: {service}")
    known = set()
    for path in glob.glob(os.path.join(REPO, "roles", "*", "*", "meta", "install.yml")):
        name = path.split(os.sep)[-3]
        known.add(name)
        if name in services:
            with open(path) as handle:
                meta = yaml.safe_load(handle) or {}
            problems += [
                var["name"]
                for var in meta.get("inventory_vars") or []
                if var.get("type") in ("secret", "secret_prompt", "config") and not config.get(var["name"])
            ]
    for service in services:
        if service not in known and not os.path.isdir(os.path.join(REPO, "roles", "platform", service)):
            problems.append(f"unknown service: {service}")
    return problems


if __name__ == "__main__":
    with open(sys.argv[1]) as handle:
        found = missing(yaml.safe_load(handle) or {})
    for key in found:
        print(f"  missing or invalid: {key}", file=sys.stderr)
    sys.exit(1 if found else 0)
