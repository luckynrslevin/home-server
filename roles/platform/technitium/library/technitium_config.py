#!/usr/bin/python
"""Bring the settings and local zones of a Technitium DNS Server to a given state.

Technitium reads its environment variables only on the very first start, so
everything after that goes through its HTTP API. Changes only what differs.
"""
from __future__ import annotations

import ipaddress
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from ansible.module_utils.basic import AnsibleModule

DOCUMENTATION = r"""
module: technitium_config
short_description: Configure a Technitium DNS Server through its HTTP API
options:
  url: {type: str, required: true, description: Base URL of the web console.}
  password: {type: str, required: true, description: Password of the admin account.}
  settings: {type: dict, default: {}, description: Keys as in the settings API.}
  zones:
    type: list
    elements: dict
    default: []
    description: >-
      C(name) (domain, or a network in CIDR notation for its reverse zone)
      and C(records), a list of C(name) and C(ip). With C(forwarder) (IP
      address or C(this-server)) a conditional forwarder zone, which asks
      there for everything it does not contain; without it a primary zone,
      which answers everything itself.
      Zones and records made by this module carry a comment; those that are
      no longer listed are deleted. Everything else is left alone.
  sso:
    type: dict
    default: {}
    description: >-
      Sign-in through OpenID Connect: C(authority), C(client_id),
      C(client_secret) and C(admin_group), whose members become
      administrators. Empty switches it off. The server never returns the
      secret, so a changed one is applied but not reported.
  wait_blocklists: {type: bool, default: false, description: Load the block lists if there are none yet and wait for them.}
  timeout: {type: int, default: 120, description: Seconds to wait for the server and the block lists.}
"""

MARK = "Managed by Ansible (home-server)"


class ApiError(Exception):
    pass


class Api:
    def __init__(self, url):
        self.url, self.token = url.rstrip("/") + "/api/", None

    def __call__(self, path, **params):
        headers = {"Authorization": "Bearer " + self.token} if self.token else {}
        # POST body, so that passwords do not end up in any URL log.
        body = urllib.parse.urlencode(params).encode()
        request = urllib.request.Request(self.url + path, body, headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = json.load(response)
        if answer.get("status") != "ok":
            raise ApiError(f"{path}: {answer.get('errorMessage') or answer.get('status')}")
        return answer.get("response", answer)

    def login(self, password, timeout=0):
        """True if the password is right; waits until the server answers."""
        self.token = None
        end = time.time() + timeout
        while True:
            try:
                self.token = self("user/login", **{"user": "admin", "pass": password})["token"]
                return True
            except ApiError as error:
                if "invalid username or password" in str(error).lower():
                    return False
                raise
            except (OSError, ValueError):
                if time.time() >= end:
                    raise
                time.sleep(2)


def reverse_zone(network):
    """Reverse zone of an IPv4 network, on a whole octet (as Technitium does)."""
    net = ipaddress.ip_network(network, strict=False)
    octets = str(net.network_address).split(".")[:max(1, net.prefixlen // 8)]
    return ".".join(reversed(octets)) + ".in-addr.arpa"


def wire(value):
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, list):
        return ",".join(value) or "false"  # "false" empties a list
    return str(value)


def differs(current, wanted):
    if isinstance(wanted, list):
        return [str(x) for x in current or []] != wanted
    if isinstance(wanted, bool):
        return bool(current) != wanted
    return str("" if current is None else current) != str(wanted)


def wanted_zones(zones):
    result = {}
    for zone in zones:
        name = reverse_zone(zone["name"]) if "/" in zone["name"] else zone["name"].rstrip(".").lower()
        entries = result.setdefault(name, set())
        if zone.get("forwarder"):
            entries.add((name, "FWD", str(zone["forwarder"])))
        for record in zone.get("records") or []:
            entries.add((record["name"].rstrip(".").lower(), "A", str(record["ip"])))
    return result


def zone_type(entries):
    return "Forwarder" if any(kind == "FWD" for _, kind, _ in entries) else "Primary"


def records(api, zone):
    """Records of this module, and whether the zone also has others."""
    ours, others = set(), False
    for record in api("zones/records/get", domain=zone, zone=zone, listZone="true")["records"]:
        if record.get("comments") == MARK and record["type"] in ("A", "FWD"):
            data = record["rData"]
            ours.add((record["name"].lower(), record["type"], data.get("ipAddress") or data.get("forwarder")))
        elif record["type"] not in ("SOA", "NS"):  # every new zone has these
            others = True
    return ours, others


def record_params(zone, entry):
    name, kind, value = entry
    params = {"zone": zone, "domain": name, "type": kind}
    params.update({"ipAddress": value} if kind == "A" else {"forwarder": value, "protocol": "Udp"})
    return params


def sync_zones(api, zones, check, changes):
    wanted = wanted_zones(zones)
    existing = {z["name"].lower(): z for z in api("zones/list")["zones"] if not z.get("internal")}
    for name in sorted(set(existing) - set(wanted)):
        if existing[name]["type"] not in ("Forwarder", "Primary"):
            continue
        ours, others = records(api, name)
        if ours:
            changes.append(f"zone {name}: delete" + (" own records" if others else ""))
            if not check and others:
                for entry in sorted(ours):
                    api("zones/records/delete", **record_params(name, entry))
            elif not check:
                api("zones/delete", zone=name)
    for name in sorted(wanted):
        kind = zone_type(wanted[name])
        found = existing[name]["type"] if name in existing else None
        current = set()
        if found:
            if found in ("Forwarder", "Primary"):
                current, others = records(api, name)
            if found not in ("Forwarder", "Primary") or (others and (not current or found != kind)):
                raise ApiError(f"zone {name} has records made by hand; delete the zone or drop it from the config")
        if found != kind:
            current = set()
            changes.append(f"zone {name}: {'change to' if found else 'create'} {kind}")
            if check:
                continue
            if found:
                api("zones/delete", zone=name)
            extra = {"initializeForwarder": "false"} if kind == "Forwarder" else {}
            api("zones/create", zone=name, type=kind, **extra)
        # Add before deleting, so that a name is never without an answer.
        for entry in sorted(wanted[name] - current):
            changes.append(f"zone {name}: add {' '.join(entry)}")
            if not check:
                extra = {"dnssecValidation": "false"} if entry[1] == "FWD" else {"ttl": 300}
                api("zones/records/add", comments=MARK, **record_params(name, entry), **extra)
        for entry in sorted(current - wanted[name]):
            changes.append(f"zone {name}: remove {' '.join(entry)}")
            if not check:
                api("zones/records/delete", **record_params(name, entry))


def sync_sso(api, sso, check, changes):
    """Returns True if the web console may restart because of the change."""
    current = api("admin/sso/get")
    if not sso:
        if not current["ssoEnabled"]:
            return False
        changes.append("sign-in: off")
        if not check:
            api("admin/sso/set", ssoEnabled="false")
        return not check
    group_map = [{"remoteGroup": sso["admin_group"], "localGroup": "Administrators"}]
    wanted = {"ssoEnabled": True, "ssoAuthority": sso["authority"], "ssoClientId": sso["client_id"],
              "ssoMetadataAddress": None, "ssoScopes": ["email", "groups", "openid", "profile"],
              "ssoAllowSignup": True, "ssoAllowSignupOnlyForMappedUsers": True, "ssoGroupMap": group_map}
    found = {**current, "ssoScopes": sorted(current["ssoScopes"])}
    differ = [key for key, value in wanted.items() if found.get(key) != value]
    if not current["ssoClientSecret"]:
        differ.append("ssoClientSecret")
    changes += [f"sign-in: {key}" for key in differ]
    if check:
        return False
    # Always sent, for the secret (e.g. after restoring an older backup). The
    # console restarts only if something is different.
    api("admin/sso/set", ssoEnabled="true", ssoAuthority=sso["authority"], ssoClientId=sso["client_id"],
        ssoClientSecret=sso["client_secret"], ssoMetadataAddress="",
        ssoScopes="|".join(wanted["ssoScopes"]), ssoAllowSignup="true",
        ssoAllowSignupOnlyForMappedUsers="true", ssoGroupMap=f"{sso['admin_group']}|Administrators")
    return True


def main():
    module = AnsibleModule(
        argument_spec={
            "url": {"type": "str", "required": True},
            "password": {"type": "str", "required": True, "no_log": True},
            "settings": {"type": "dict", "default": {}},
            "zones": {"type": "list", "elements": "dict", "default": []},
            "sso": {"type": "dict", "default": {}, "no_log": True},
            "wait_blocklists": {"type": "bool", "default": False},
            "timeout": {"type": "int", "default": 120},
        },
        supports_check_mode=True,
    )
    p, check, changes = module.params, module.check_mode, []
    api = Api(p["url"])
    try:
        if not api.login(p["password"], p["timeout"]):
            # "admin" is the password after a reset (tasks/reset-password.yml).
            if check or not api.login("admin"):
                module.fail_json(msg="Technitium refuses the admin password", password_refused=True)
            api("user/changePassword", **{"pass": "admin", "newPass": p["password"]})
            changes.append("admin password")
        try:
            current = api("settings/get")
            unknown = sorted(set(p["settings"]) - set(current))
            if unknown:
                raise ApiError("settings this version does not have: " + ", ".join(unknown))
            update = {k: v for k, v in p["settings"].items() if differs(current[k], v)}
            if update:
                changes += [f"setting {key}" for key in sorted(update)]
                if not check:
                    current = api("settings/set", **{k: wire(v) for k, v in update.items()})
            sync_zones(api, p["zones"], check, changes)

            def loaded():
                return api("dashboard/stats/get", type="LastHour")["stats"]["blockListZones"]

            blocked = loaded()
            if p["wait_blocklists"] and current.get("blockListUrls") and not blocked and not check:
                # After a failed download Technitium only tries again a day later.
                if "blockListUrls" not in update:
                    api("settings/forceUpdateBlockLists")
                end = time.time() + p["timeout"]
                while not blocked and time.time() < end:
                    time.sleep(2)
                    blocked = loaded()
            restart = sync_sso(api, p["sso"], check, changes)
        finally:
            api("user/logout")
        if restart:
            time.sleep(4)  # it stops two seconds after the answer
            if not api.login(p["password"], p["timeout"]):
                raise ApiError("no login after the restart of the web console")
            api("user/logout")
    except (ApiError, OSError, ValueError, KeyError) as error:
        module.fail_json(msg=f"{type(error).__name__}: {error}", changes=changes)
    module.exit_json(changed=bool(changes), changes=changes, block_list_zones=blocked,
                     forwarders=current.get("forwarders") or [], version=current.get("version"))


if __name__ == "__main__":
    main()
