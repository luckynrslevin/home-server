# Lookup: values the selected services bring with them, read from each
# role's meta/install.yml (side_effects).
#
#   lookup('service_defaults', 'my_linux_users', services, overrides={...})
#   lookup('service_defaults', 'caddy_reverse_proxy_services', services, overrides=[...])
#   lookup('service_defaults', 'oidc_clients', services)
#
# Used by inventory/group_vars/all.yml. It lives next to the playbooks so
# that Ansible finds it without any ansible.cfg setting.
from __future__ import annotations

import glob
import os

import yaml

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

ROLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "roles")
# Mandatory and needed by every other web UI, so never left out.
ALWAYS = ["caddy"]


def side_effects(services, key, roles_dir=ROLES_DIR):
    """The side_effects.<key> of every selected service that declares it."""
    wanted = set(ALWAYS) | set(services or [])
    for path in sorted(glob.glob(os.path.join(roles_dir, "*", "*", "meta", "install.yml"))):
        if path.split(os.sep)[-3] in wanted:
            with open(path) as handle:
                value = ((yaml.safe_load(handle) or {}).get("side_effects") or {}).get(key)
            if value:
                yield value


def linux_users(services, overrides=None, roles_dir=ROLES_DIR):
    users = {}
    for entry in side_effects(services, "my_linux_users", roles_dir):
        users.update({name: dict(props) for name, props in entry.items()})
    for name, props in (overrides or {}).items():
        users[name] = {**users.get(name, {}), **props}
    return users


def proxy_routes(services, overrides=None, roles_dir=ROLES_DIR):
    routes = {}
    for entry in side_effects(services, "caddy_reverse_proxy_services", roles_dir):
        routes.update({route["subdomain"]: dict(route) for route in entry})
    for route in overrides or []:
        sub = route["subdomain"]
        routes[sub] = {**routes.get(sub, {}), **route}
    return [routes[sub] for sub in sorted(routes)]


def oidc_clients(services, overrides=None, roles_dir=ROLES_DIR):
    """Sign-in clients the selected apps register at the OIDC provider."""
    clients = {}
    for entry in side_effects(services, "oidc_clients", roles_dir):
        clients.update({client["client_id"]: dict(client) for client in entry})
    return [clients[cid] for cid in sorted(clients)]


KINDS = {"my_linux_users": linux_users, "caddy_reverse_proxy_services": proxy_routes,
         "oidc_clients": oidc_clients}


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        if len(terms) != 2 or terms[0] not in KINDS:
            raise AnsibleError("usage: lookup('service_defaults', %s, services)" % "|".join(KINDS))
        return [KINDS[terms[0]](list(terms[1]), kwargs.get("overrides"))]
