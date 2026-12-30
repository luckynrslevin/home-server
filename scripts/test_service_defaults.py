#!/usr/bin/env python3
"""Checks for playbooks/lookup_plugins/service_defaults.py against the real roles.

    python3 scripts/test_service_defaults.py      (needs ansible-core + PyYAML)
"""
import glob
import importlib.util
import os
import sys

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "service_defaults", os.path.join(REPO, "playbooks", "lookup_plugins", "service_defaults.py"))
sd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sd)

everything = sorted(p.split(os.sep)[-3] for p in glob.glob(os.path.join(REPO, "roles/*/*/meta/install.yml")))

users = sd.linux_users(everything)
uids = [u["uid"] for u in users.values()]
assert len(uids) == len(set(uids)), f"UID collision: {users}"
assert 1000 not in uids, "1000 belongs to the admin user"
assert sd.linux_users([]) == {"webproxy": {"uid": 1011, "gid": 1011}}

routes = sd.proxy_routes(everything)
subs = [r["subdomain"] for r in routes]
assert subs == sorted(set(subs)), f"duplicate or unsorted subdomains: {subs}"
assert sd.proxy_routes(["dashboard", "os-base"]) == []

assert sd.linux_users(["syncthing"], {"syncthg": {"uid": 2000}})["syncthg"] == {"uid": 2000, "gid": 1003}
merged = sd.proxy_routes(["syncthing"], [{"subdomain": "syncthing", "port": 1}, {"subdomain": "extra", "port": 2}])
assert [(r["subdomain"], r["port"]) for r in merged] == [("extra", 2), ("syncthing", 1)]
assert merged[1]["label"] == "Web UI", "an override keeps the other keys"

devices = [{"name": "Router", "url": "https://192.0.2.1/cgi-bin/luci", "subdomain": "router"},
           {"name": "NAS", "url": "http://192.0.2.20:5000", "subdomain": "nas", "sso": False},
           {"name": "Provider", "url": "https://example.com/"}]
external = {r["subdomain"]: r for r in sd.proxy_routes([], external=devices)}
assert set(external) == {"router", "nas"}, "an entry without subdomain is only a link"
assert external["router"]["upstream"] == "https://192.0.2.1"
assert external["router"]["sso"] and external["router"]["admin_only"], "protected unless told otherwise"
assert external["nas"]["upstream"] == "http://192.0.2.20:5000" and not external["nas"]["sso"]
try:
    sd.proxy_routes(["syncthing"], external=[{"name": "x", "url": "http://192.0.2.1", "subdomain": "syncthing"}])
    raise SystemExit("a subdomain of a service must be refused")
except sd.AnsibleError:
    pass

clients = sd.oidc_clients(everything)
ids = [c["client_id"] for c in clients]
assert ids == sorted(set(ids)), f"duplicate or unsorted client ids: {ids}"
for c in clients:
    assert set(c) >= {"client_id", "client_name", "subdomain", "redirect_paths", "secret_var"}, c
    assert c["subdomain"] in subs, f"client {c['client_id']} has no Caddy route"
assert sd.oidc_clients(["syncthing"]) == []

# docs/config.example.yml names every key a full installation needs.
sys.path.insert(0, os.path.join(sd.ROLES_DIR, "..", "scripts"))
from check_config import external_problems, missing  # noqa: E402

assert external_problems(devices, set()) == []
for bad in ({"name": "x", "url": "ftp://192.0.2.1"}, {"name": "x", "url": "https://a b/"},
            {"name": "x", "url": "https://user:pw@192.0.2.1"}, {"url": "http://192.0.2.1"}, "x",
            {"name": "x", "url": "http://192.0.2.1", "subdomain": "a.b"},
            {"name": "x", "url": "http://192.0.2.1", "subdomain": "taken"}):
    assert external_problems([bad], {"taken"}), f"must be refused: {bad}"

with open(os.path.join(sd.ROLES_DIR, "..", "docs", "config.example.yml")) as handle:
    example = yaml.safe_load(handle)
# pihole: only on hosts that have not moved to technitium yet (#342).
assert set(everything) - {"pihole"} <= set(example["platform_services"] + example["apps"]), "example misses a service"
assert missing(example) == [], f"docs/config.example.yml misses {missing(example)}"

print(f"OK: {len(users)} users, {len(routes)} routes, {len(clients)} OIDC clients from {len(everything)} roles")
sys.exit(0)
