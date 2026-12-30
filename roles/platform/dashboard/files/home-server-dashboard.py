#!/usr/bin/env python3
"""
Home Server Dashboard Generator

Generates a static HTML dashboard:
- One card per deployed service: status, public links, last backup
- One table of all containers: image, image age, podman-auto-update status,
  mounted volumes
The look is in files/brand/, which the role copies to /var/www/dashboard/brand/.

Auto-discovery contract:
- Enabled services and the domain come from /etc/home-server-dashboard.json,
  written by the dashboard role at deploy time (no secrets).
- Display metadata comes from each role's roles/<layer>/<svc>/meta/install.yml:
    display_name                                        -> name on the card
    dashboard.text, dashboard.icon (both optional)      -> line and icon below it
    side_effects.my_linux_users (first entry)           -> rootless user / uid
    side_effects.caddy_reverse_proxy_services           -> public URLs
- Per-URL hints (optional on each caddy_reverse_proxy_services entry):
    path:  appended to the URL (e.g. /admin); default "".
    label: link text;             default = subdomain title-cased.
- Volume attribution comes from `podman inspect <container>` Mounts[],
  filtered to volume-type mounts. Bind mounts (timezone files etc.) hidden.

Runs as root (needs to su to each service user for podman queries).
Output: /var/www/dashboard/index.html       everything, for admins
        /var/www/dashboard/user/index.html  only what other accounts may open
Caddy picks the page by account when single sign-on is deployed.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from glob import glob
from urllib.parse import urlsplit, urlunsplit

try:
    import yaml
except ImportError:
    yaml = None


OUTPUT_DIR = "/var/www/dashboard"
BACKUP_STATUS = "/var/lib/home-server-backup-status.json"
BACKUP_DIR = "/var/log"
# Persistent state: last-known update status per container. Used to keep
# the previous status visible when a registry check fails (e.g. Docker Hub
# rate limit) instead of falling back to "Unknown".
STATE_PATH = "/var/lib/home-server-dashboard/state.json"
# Written by scripts/releases.py: newer releases of this project, last upgrade.
RELEASES_PATH = "/var/lib/home-server-releases/state.json"

# Default install layout: homeserver.sh deploys to /home/ansible/home-server.
# Both paths are overridable via CLI args / env vars for other installs.
DEFAULT_CONFIG = "/etc/home-server-dashboard.json"
DEFAULT_ROLES_DIR = "/home/ansible/home-server/roles"

# Services that have no UI / no dashboard tile. caddy fronts everything and
# isn't itself a "service" the operator cares to watch from the dashboard;
# os-* are pure host-config roles; backup runs from a timer.
DASHBOARD_HIDDEN_SERVICES = {
    "caddy", "dashboard", "os-base", "os-audio", "backup",
}


# ---------------------------------------------------------------------------
# Inventory + meta loading
# ---------------------------------------------------------------------------

def _safe_yaml_load(path):
    """yaml.safe_load. Returns None if the file is missing or empty."""
    if not os.path.exists(path):
        return None
    if yaml is None:
        raise SystemExit(
            "PyYAML required: `dnf install python3-pyyaml` (the dashboard "
            "role's tasks/main.yml installs this on deploy)."
        )
    with open(path) as f:
        return yaml.safe_load(f)


def load_host_config(path):
    """Return {platform_services, apps, caddy_domain, nas_host_display,
    external_services, admin_subdomains} from the file the dashboard role writes at deploy time. It holds no secrets."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {}
    return {
        "platform_services": doc.get("platform_services") or [],
        "apps": doc.get("apps") or [],
        "caddy_domain": doc.get("caddy_domain") or "",
        "nas_host_display": doc.get("nas_host_display") or "",
        "accounts_form": bool(doc.get("accounts_form")),
        "external_services": doc.get("external_services") or [],
        "admin_subdomains": set(doc.get("admin_subdomains") or []),
    }


def load_role_meta(roles_dir, service):
    """Return meta/install.yml for a service (searching platform/ then apps/),
    or None if neither exists."""
    for layer in ("platform", "apps"):
        path = os.path.join(roles_dir, layer, service, "meta", "install.yml")
        if os.path.exists(path):
            return _safe_yaml_load(path) or {}
    return None


def discover_role_timer_units(roles_dir, service):
    """Parse the role's quadlets to find `*.timer[.j2]` units.

    Used by gather_service to surface "Scheduled — next at <time>"
    for oneshot+timer services (e.g. backup) whose
    container only exists during the brief daily run. Without this,
    such services badge "Stopped" between runs, which is technically
    accurate but UX-misleading.

    Returns a set of systemd unit names like {"home-server-backup.timer"}.
    """
    units = set()
    for layer in ("platform", "apps"):
        base = os.path.join(roles_dir, layer, service)
        for quadlet_dir, suffix in (
            (os.path.join(base, "templates", "quadlets"), ".timer.j2"),
            (os.path.join(base, "files",     "quadlets"), ".timer"),
        ):
            if not os.path.isdir(quadlet_dir):
                continue
            for entry in os.listdir(quadlet_dir):
                if entry.endswith(suffix):
                    name = entry[: -len(suffix)]
                    units.add(name + ".timer")
    return units


def discover_role_container_names(roles_dir, service):
    """Parse the role's quadlets to find which container names it owns.

    Why: roles that share a rootless user
    can't be distinguished by `podman ps --user <u>` alone — both would
    return the union. Filtering the dashboard's container list by names
    declared in each role's own quadlets keeps the per-role tables
    accurate.

    Logic: walk `templates/quadlets/*.container.j2` and
    `files/quadlets/*.container` for the role. Each quadlet's container
    name is either explicit via `ContainerName=<name>` (with `%N` =
    quadlet basename), or implicit (= basename without .container[.j2]).
    Returns a set of names; empty set means "no allowlist" → no
    filtering applied.
    """
    names = set()
    for layer in ("platform", "apps"):
        base = os.path.join(roles_dir, layer, service)
        for quadlet_dir, suffix in (
            (os.path.join(base, "templates", "quadlets"), ".container.j2"),
            (os.path.join(base, "files",     "quadlets"), ".container"),
        ):
            if not os.path.isdir(quadlet_dir):
                continue
            for entry in os.listdir(quadlet_dir):
                if not entry.endswith(suffix):
                    continue
                quadlet_basename = entry[: -len(suffix)]
                path = os.path.join(quadlet_dir, entry)
                # Default name from filename; overridden by an explicit
                # ContainerName= line (which may use %N to mean the
                # systemd unit name = the quadlet basename, or a Jinja
                # var like {{ podman_quadlet_app_name }} that the
                # podman_quadlet Galaxy role resolves to the role name
                # at deploy time). Jinja-templated names fall back to
                # the quadlet basename since podman_quadlet defaults
                # match that convention.
                resolved = quadlet_basename
                try:
                    with open(path) as fh:
                        for line in fh:
                            m = re.match(r"^\s*ContainerName=(.+?)\s*$", line)
                            if m:
                                val = m.group(1).strip()
                                if val == "%N" or "{{" in val or "{%" in val:
                                    resolved = quadlet_basename
                                else:
                                    resolved = val
                                break
                except Exception:
                    pass
                names.add(resolved)
    return names


def build_service_specs(inventory, roles_dir):
    """Translate inventory + role meta into the per-service display spec
    consumed by the rest of the generator. One entry per visible service."""
    specs = []
    # What people use first, what keeps it running after that.
    enabled = list(inventory["apps"]) + list(inventory["platform_services"])
    caddy_domain = inventory["caddy_domain"]
    for svc in enabled:
        if svc in DASHBOARD_HIDDEN_SERVICES:
            continue
        meta = load_role_meta(roles_dir, svc)
        if meta is None:
            # No meta/install.yml — surface the service anyway with the
            # raw service id so the operator notices something's off.
            specs.append({
                "id": svc,
                "name": svc,
                "user": None,
                "urls": [],
                "rootful": False,
                "container_names": set(),
                "timer_units": set(),
                "_warn": f"No meta/install.yml found for {svc}",
            })
            continue
        side = meta.get("side_effects") or {}
        users = side.get("my_linux_users") or {}
        user = next(iter(users.keys()), None) if users else None
        routes = side.get("caddy_reverse_proxy_services") or []
        urls = []
        for r in routes:
            sub = r.get("subdomain")
            if not sub:
                continue
            # `hidden: true` keeps the caddy route but skips the dashboard
            # link — useful for internal subdomains that Caddy
            # must proxy but the operator doesn't browse to.
            if r.get("hidden"):
                continue
            label = r.get("label") or sub.replace("-", " ").title()
            path = r.get("path") or ""
            urls.append({
                "label": label,
                "url": f"https://{sub}.{caddy_domain}{path}",
                "admin_only": sub in inventory["admin_subdomains"],
            })
        look = meta.get("dashboard") or {}
        specs.append({
            "id": svc,
            "name": meta.get("display_name") or svc,
            "text": look.get("text", ""),
            "icon": look.get("icon", ""),
            "user": user,
            "urls": urls,
            # rootful flag: roles like shairportsync set this so the
            # container query runs as root (host namespace) instead of
            # `su - <user>` into the rootless user that owns nothing.
            "rootful": bool(meta.get("rootful")),
            # Allowlist of container names owned by this role's quadlets.
            # Filters podman ps output so co-tenant roles running as the same
            # user don't show each other's containers.
            "container_names": discover_role_container_names(roles_dir, svc),
            # Systemd .timer units the role owns. Used so a
            # oneshot+timer service (like backup) badges
            # "Scheduled — next at …" instead of a misleading
            # "Stopped" between fires.
            "timer_units": discover_role_timer_units(roles_dir, svc),
        })
    return specs


# ---------------------------------------------------------------------------
# Podman helpers (unchanged from the pre-rewrite generator)
# ---------------------------------------------------------------------------

def run_cmd(cmd, timeout=30):
    """Run a shell command and return stdout."""
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout,
        )
        return result.stdout.strip()
    except (subprocess.TimeoutExpired, Exception):
        return ""


def _podman_wrap(inner, user, rootful):
    """Wrap a podman invocation so it runs in the right user-namespace.
    Rootful: invoke directly (the generator already runs as root).
    Rootless: su into the service user so the per-user podman is queried."""
    if rootful:
        return "%s 2>/dev/null" % inner
    return "su - %s -c '%s' 2>/dev/null" % (user, inner)


def get_containers(user, rootful=False):
    """Get running containers — rootless or rootful per `rootful` flag."""
    output = run_cmd(_podman_wrap("podman ps --format json", user, rootful))
    if not output:
        return []
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        return []


def get_container_inspect(user, name, rootful=False):
    """Inspect a specific container."""
    output = run_cmd(_podman_wrap("podman inspect %s" % name, user, rootful))
    if not output:
        return None
    try:
        data = json.loads(output)
        return data[0] if data else None
    except json.JSONDecodeError:
        return None


def get_image_inspect(user, image_id, rootful=False):
    """Inspect a container image."""
    output = run_cmd(
        _podman_wrap("podman image inspect %s" % image_id, user, rootful)
    )
    if not output:
        return None
    try:
        data = json.loads(output)
        return data[0] if data else None
    except json.JSONDecodeError:
        return None


def get_volume_size(user, volume_name, rootful=False):
    """Return the on-disk size of a volume in bytes, or None on failure.

    Rootless: `podman unshare du -sb` so the user namespace maps
    container-internal UIDs back to the host user (otherwise du can't
    read the contents). Rootful: plain du on the volume mountpoint.
    """
    if rootful:
        cmd = (
            "du -sb \"$(podman volume inspect %s --format '{{.Mountpoint}}')\" "
            "2>/dev/null"
        ) % volume_name
    else:
        inner = (
            "podman unshare du -sb "
            "\"$(podman volume inspect %s --format {{.Mountpoint}})\""
        ) % volume_name
        cmd = _podman_wrap(inner, user, False)
    output = run_cmd(cmd, timeout=300)
    if not output:
        return None
    try:
        return int(output.split()[0])
    except (ValueError, IndexError):
        return None


def _systemctl_user_cmd(inner, user, rootful):
    """Wrap a systemctl --user invocation with the env it needs.

    Different from _podman_wrap because systemctl --user requires
    XDG_RUNTIME_DIR + DBUS_SESSION_BUS_ADDRESS to find the user's
    session bus — `su -` doesn't set those up (modern systemd).
    Rootful skips the user entirely (host-scope systemctl).
    """
    if rootful:
        return "%s 2>/dev/null" % inner
    return (
        'uid=$(id -u %s 2>/dev/null) && '
        'sudo -u %s '
        'XDG_RUNTIME_DIR=/run/user/$uid '
        'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus '
        '%s 2>/dev/null'
    ) % (user, user, inner)


def get_timer_next_run(user, timer_unit, rootful=False):
    """Return next-fire timestamp for a systemd .timer (user-scope),
    formatted as 'YYYY-MM-DD HH:MM' local, or None if not set.

    Reads NextElapseUSecRealtime from `systemctl show`. systemd 250+
    prints it as a human-readable timestamp ('Mon 2026-06-01 03:00:00
    CEST'); older versions print raw microseconds. Handle both.
    """
    show = "systemctl %sshow %s -p NextElapseUSecRealtime --value" % ("" if rootful else "--user ", timer_unit)
    # A system timer is asked directly: root has no user session to ask.
    cmd = show if rootful else _systemctl_user_cmd(show, user, rootful)
    out = run_cmd(cmd, timeout=10)
    if not out:
        return None
    text = out.strip()
    if not text or text == "0":
        return None
    # Newer systemd: 'Day YYYY-MM-DD HH:MM:SS TZ'. Take YYYY-MM-DD HH:MM.
    parts = text.split()
    if len(parts) >= 3 and "-" in parts[1] and ":" in parts[2]:
        return "%s %s" % (parts[1], parts[2][:5])
    # Older systemd: raw microseconds since epoch.
    try:
        us = int(text)
        if us == 0:
            return None
        return datetime.fromtimestamp(us / 1_000_000).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OSError):
        return None


def get_auto_update_status(user, rootful=False):
    """Get update status using podman auto-update --dry-run.

    Returns a dict mapping container name to update status:
    'pending' = update available, 'false' = up to date, 'true' = updated,
    'failed' = registry check failed (e.g. Docker Hub anonymous rate limit).
    """
    output = run_cmd(
        _podman_wrap("podman auto-update --dry-run --format json", user, rootful),
        timeout=60,
    )
    if not output:
        return {}
    try:
        data = json.loads(output)
        return {item["ContainerName"]: item["Updated"] for item in data}
    except (json.JSONDecodeError, KeyError):
        return {}


def load_backup_status(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def backup_time(iso):
    """'2026-12-31T02:00:11.5+01:00' -> '2026-12-31 02:00'."""
    return str(iso or "")[:16].replace("T", " ")


def get_last_backup(service_id, status):
    """When the newest backup of a service that succeeded was made."""
    success = (status.get("apps", {}).get(service_id) or {}).get("last_success") or {}
    return backup_time(success.get("time")) or None


def backup_is_active():
    state = subprocess.run(["systemctl", "is-active", "home-server-backup.service"],
                           capture_output=True, text=True, check=False).stdout.strip()
    return state in ("active", "activating")


# ---------------------------------------------------------------------------
# State (persistent update-status fallback)
# ---------------------------------------------------------------------------

def load_state(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(path, state):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(state, f)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_size(num_bytes):
    if num_bytes is None:
        return "?"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            if unit == "B":
                return "%d %s" % (int(size), unit)
            return "%.1f %s" % (size, unit)
        size /= 1024.0
    return "%.1f PB" % size


def format_date(iso_str):
    if not iso_str:
        return "unknown"
    try:
        for fmt in (
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S",
        ):
            try:
                dt = datetime.strptime(iso_str[:26], fmt)
                return dt.strftime("%Y-%m-%d %H:%M")
            except ValueError:
                continue
        return iso_str[:19]
    except Exception:
        return str(iso_str)[:19]


def html_escape(s):
    return (
        str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ---------------------------------------------------------------------------
# Per-service data gathering
# ---------------------------------------------------------------------------

def gather_service(spec, last_known, backup_status, nas_host_display):
    """Resolve a service spec into rendered display data: aggregate status,
    container rows (each with its own image / update status / volumes), and
    last-backup."""
    user = spec.get("user")
    rootful = bool(spec.get("rootful"))
    allowlist = spec.get("container_names") or set()
    if user is None and not rootful:
        return {
            **{key: spec.get(key, "") for key in ("name", "text", "icon")},
            "warn": spec.get("_warn", "no rootless user declared in meta"),
            "urls": spec.get("urls", []),
            "running": False,
            "containers": [],
            "last_backup": None,
        }

    containers = get_containers(user, rootful=rootful)
    update_status = get_auto_update_status(user, rootful=rootful)
    container_rows = []
    for ct in containers:
        ct_names = ct.get("Names")
        ct_name = (
            ct_names[0] if isinstance(ct_names, list) and ct_names
            else ct_names or ""
        )
        if "infra" in ct_name:
            # Pod infra containers carry no useful info for the operator.
            continue
        # Allowlist filter: only show containers declared by this role's
        # quadlets. Skip when the role has no quadlets (empty allowlist),
        # since "show everything the user owns" is the right behaviour
        # for single-tenant roles.
        if allowlist and ct_name not in allowlist:
            continue
        image = ct.get("Image", "")
        image_id = ct.get("ImageID", "")

        img_info = get_image_inspect(user, image_id, rootful=rootful) or {}
        created = img_info.get("Created", "")

        # Per-container mounted volumes — filter to volume-type (not bind),
        # since bind mounts are typically host config files (timezone, etc.)
        # the operator doesn't track on the dashboard.
        inspect = get_container_inspect(user, ct_name, rootful=rootful) or {}
        ct_volumes = []
        for m in inspect.get("Mounts") or []:
            if m.get("Type") != "volume":
                continue
            name = m.get("Name")
            if name:
                ct_volumes.append({
                    "name": name,
                    "size": get_volume_size(user, name, rootful=rootful),
                })

        # Update status with persistent-state fallback: see the long comment
        # in the previous generator main(). 'failed' means the registry check
        # errored (rate limit etc.); reuse the last known status rather than
        # flipping the badge to Unknown.
        raw = update_status.get(ct_name, "")
        if raw == "pending":
            update_available = True
            last_known[ct_name] = "pending"
        elif raw in ("false", "true"):
            update_available = False
            last_known[ct_name] = raw
        elif raw == "failed":
            fallback = last_known.get(ct_name)
            if fallback == "pending":
                update_available = True
            elif fallback in ("false", "true"):
                update_available = False
            else:
                update_available = None
        else:
            update_available = None

        container_rows.append({
            "name": ct_name,
            "image": image,
            "created": created,
            "update_available": update_available,
            "volumes": ct_volumes,
        })

    # Timer-driven services with no live containers: query the earliest
    # next-fire from their declared *.timer units so we can badge
    # "Scheduled" instead of "Stopped" in the caption.
    next_run = None
    if not container_rows:
        for timer_unit in (spec.get("timer_units") or set()):
            t = get_timer_next_run(user, timer_unit, rootful=rootful)
            if t and (next_run is None or t < next_run):
                next_run = t

    return {
        **{key: spec.get(key, "") for key in ("name", "text", "icon")},
        "urls": spec.get("urls", []),
        "running": bool(container_rows),
        "containers": container_rows,
        "last_backup": get_last_backup(spec["id"], backup_status),
        "nas_host_display": nas_host_display,
        "next_run": next_run,
    }


# ---------------------------------------------------------------------------
# HTML render. Colours, picture and layout: files/brand/dashboard.css
# ---------------------------------------------------------------------------

# Sent to home-server-accounts.py through Caddy, which admits admins only.
# Texts from the server are inserted as text, never as HTML.
ACCOUNTS_FORM = """<form class="form" id="account">
<h2>Add a user</h2>
<p>Creates a normal account for single sign-on and in Paperless, Immich
and Jellyfin, as far as they are installed. This takes a few minutes and
signs everybody out of the dashboard once. Note the password first. If Paperless has an
account of the same name already, or Immich one with the same e-mail address,
the new user gets that one.</p>
<div class="fields">
<label>Login name <input name="name" required maxlength="31"
 pattern="[a-z0-9][a-z0-9._\\-]*" autocomplete="off" autocapitalize="none"
 title="Lower case letters, digits, dot, hyphen, underscore"></label>
<label>E-mail <input name="email" type="email" required maxlength="254" autocomplete="off"></label>
<label>Password <input name="password" type="password" required minlength="8" maxlength="128"
 autocomplete="new-password"></label>
</div>
<div><button type="submit">Add user</button>
<button type="button" id="generate">Generate password</button></div>
<p id="account-status" role="status"></p>
</form>
<script>
(() => {
  const form = document.getElementById("account");
  const line = document.getElementById("account-status");
  const button = form.querySelector("button[type=submit]");
  const call = (options = {}) => fetch("/api/accounts", {
    ...options, redirect: "manual",
    headers: {Accept: "application/json", "Content-Type": "application/json"}});
  let waiting = false;
  const show = (s) => {
    waiting = s.state === "running";
    button.disabled = waiting;
    if (waiting) line.textContent = `Setting up ${s.name || "the account"} …`;
    if (s.state === "failed") line.textContent = `${s.name ? s.name + ": " : ""}${s.message}`;
    if (s.state === "done") line.textContent = `${s.name} is set up and can sign in. ` +
      "Copy ~/.config/homeserver/config.yml from the server over your copy of the file, " +
      "or the account is lost the next time you apply that copy.";
    if (waiting) setTimeout(poll, 5000);
  };
  // Authelia has restarted. No automatic reload: it would drop a generated
  // password before anybody has noted it.
  const signedOut = (answer) => {
    if (answer.type !== "opaqueredirect" && answer.status !== 401) return false;
    const link = document.createElement("a");
    link.href = "/";
    link.textContent = "sign in again";
    line.replaceChildren("You have been signed out. Note the password, then ", link, " to see the result.");
    return true;
  };
  const poll = async () => {
    try {
      const answer = await call();
      if (waiting && signedOut(answer)) return;
      if (answer.ok) return show(await answer.json());
    } catch (error) { /* the portal is restarting */ }
    if (waiting) setTimeout(poll, 5000);
  };
  document.getElementById("generate").onclick = () => {
    const letters = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789-_+=.!:";
    const bytes = crypto.getRandomValues(new Uint8Array(20));
    form.password.type = "text";
    form.password.value = Array.from(bytes, (b) => letters[b % 64]).join("");
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    button.disabled = true;
    try {
      const answer = await call({method: "POST", body: JSON.stringify({
        name: form.elements.name.value, email: form.elements.email.value,
        password: form.elements.password.value})});
      if (signedOut(answer)) return;
      const data = await answer.json();
      if (answer.ok) return show({state: "running", name: form.elements.name.value});
      line.textContent = data.message;
    } catch (error) { line.textContent = "The server did not answer. Try again."; }
    button.disabled = false;
  };
  poll();
})();
</script>"""


# Shown to admins next to the note about a new major version.
UPGRADE_BUTTON = """<button type="button" id="upgrade" data-release="%s">Back up and upgrade to %s</button>
<p id="upgrade-status" role="status"></p>
<script>
(() => {
  const button = document.getElementById("upgrade");
  const line = document.getElementById("upgrade-status");
  const release = button.dataset.release;
  const steps = {prepare: "Preparing", backup: "Making a backup", install: "Installing"};
  const call = (options = {}) => fetch("/api/upgrade", {
    ...options, redirect: "manual",
    headers: {Accept: "application/json", "Content-Type": "application/json"}});
  let waiting = false;
  const again = () => setTimeout(poll, 5000);
  const show = (s) => {
    if (s.state === "running") {
      waiting = button.disabled = true;
      line.textContent = `${steps[s.step] || "Running"} … This can take an hour or longer. ` +
        "The services are not available at times. You can close this page.";
      return again();
    }
    button.disabled = false;
    if (s.state === "failed") line.textContent = s.message;
    if (s.state === "done" && waiting) {
      button.disabled = true;
      line.textContent = `${s.release} is installed. home_server_release in ` +
        "~/.config/homeserver/config.yml on the server has changed: update your copy of the file.";
    }
    waiting = false;
  };
  const poll = async () => {
    try {
      const answer = await call();
      if (waiting && (answer.type === "opaqueredirect" || answer.status === 401)) {
        const link = document.createElement("a");
        link.href = "/";
        link.textContent = "Sign in again";
        return line.replaceChildren("The upgrade goes on, but you have been signed out. ", link, " to see the result.");
      }
      if (answer.ok) return show(await answer.json());
    } catch (error) { /* Caddy is restarting */ }
    if (waiting) again();
  };
  button.onclick = async () => {
    if (!confirm(`Upgrade to ${release} now? Read the release notes first. ` +
                 "A backup is made before; if it fails, nothing is changed.")) return;
    button.disabled = true;
    try {
      const answer = await call({method: "POST", body: JSON.stringify({release})});
      const data = await answer.json();
      if (answer.ok) return show(data);
      line.textContent = data.message;
    } catch (error) { line.textContent = "The server did not answer. Reload the page."; }
    button.disabled = false;
  };
  poll();
})();
</script>"""


BACKUP_BUTTON = """<button type="button" id="backup-now">Back up now</button>
<p id="backup-status" role="status"></p>
<script>
(() => {
  const button = document.getElementById("backup-now");
  const line = document.getElementById("backup-status");
  const call = (options = {}) => fetch("/api/backup", {
    ...options, redirect: "manual",
    headers: {Accept: "application/json", "Content-Type": "application/json"}});
  let waiting = false;
  const again = () => setTimeout(poll, 5000);
  const show = (s) => {
    if (s.state === "running") {
      waiting = button.disabled = true;
      line.textContent = `A backup is running${s.current ? ": " + s.current : ""} … ` +
        "Each app is stopped for a short time. You can close this page.";
      return again();
    }
    button.disabled = waiting;
    if (waiting) {
      line.textContent = "The backup has ended. Loading the result …";
      setTimeout(() => location.reload(), 20000);
    }
  };
  const poll = async () => {
    try {
      const answer = await call();
      if (answer.ok) return show(await answer.json());
    } catch (error) { /* Caddy is restarting */ }
    if (waiting) again();
  };
  button.onclick = async () => {
    if (!confirm("Back up now? Each app is stopped for a short time.")) return;
    button.disabled = true;
    try {
      const answer = await call({method: "POST", body: "{}"});
      const data = await answer.json();
      if (answer.ok) return show(data);
      line.textContent = data.message;
    } catch (error) { line.textContent = "The server did not answer. Reload the page."; }
    button.disabled = false;
  };
  poll();
})();
</script>"""


def duration(start, end):
    try:
        seconds = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
    except (TypeError, ValueError):
        return ""
    return "%d s" % seconds if seconds < 120 else "%d min" % (seconds // 60)


def render_size(size):
    return format_size(size) if size is not None else "—"


def render_kept(app):
    """The number of backups; opens to the time and size of each."""
    kept = app.get("kept") or []
    if not kept:
        return html_escape(app.get("snapshots", "—"))
    return "<details><summary>%d</summary><ul>%s</ul></details>" % (len(kept), "".join(
        "<li>%s · %s</li>" % (html_escape(backup_time(one.get("time"))), render_size(one.get("size")))
        for one in kept))


def render_backup(status, names, active=False, next_run=None, button=False):
    """The last run and what there is per app, for admins."""
    lines = []
    errors = status.get("errors") or []
    started = html_escape(backup_time(status.get("started")))
    if not status:
        lines.append("<p>No backup has run yet.</p>")
    elif status.get("running"):
        lines.append('<p>A backup started %s is running.</p>' % started if active else
                     '<p><span class="badge warn">Interrupted</span> The backup started %s did not finish.</p>' % started)
    elif errors:
        lines.append('<p><span class="badge warn">Failed</span> Last run %s, %d error%s:</p><ul>%s</ul>' % (
            started, len(errors), "" if len(errors) == 1 else "s",
            "".join("<li>%s</li>" % html_escape(error) for error in errors[:5])))
    else:
        lines.append('<p><span class="badge current">Successful</span> Last run %s, took %s.</p>' % (
            started, duration(status.get("started"), status.get("finished"))))
    facts = []
    if next_run:
        facts.append("Next run %s" % html_escape(next_run[:16]))
    if status.get("total"):
        facts.append("%s of %s free on the storage" % (format_size(status["free"]), format_size(status["total"])))
    if facts:
        lines.append('<p class="quiet">%s</p>' % " · ".join(facts))
    lines.append(BACKUP_BUTTON if button else
                 "<p>To start one by hand, run on the server: <code>homeserver.sh backup</code></p>")
    rows = ""
    for name, app in (status.get("apps") or {}).items():
        success = app.get("last_success") or {}
        failed = ' <span class="badge warn">last run failed</span>' if app.get("ok") is False else ""
        rows += ('<tr><th scope="row">%s</th><td data-label="Last successful backup">%s%s</td>'
                 '<td data-label="Size">%s</td><td data-label="Backups kept">%s</td></tr>') % (
            html_escape(names.get(name, name) if names.get(name, name) != name else name.capitalize()), html_escape(backup_time(success.get("time")) or "never"), failed,
            render_size(success.get("size")),
            render_kept(app))
    table = ('<table class="backups"><thead><tr><th scope="col">App</th><th scope="col">Last successful backup</th>'
             '<th scope="col">Size</th><th scope="col">Backups kept</th></tr></thead><tbody>%s</tbody></table>' % rows
             if rows else "")
    return '<section class="block"><h2>Backup</h2><div class="form">%s</div>%s</section>' % ("".join(lines), table)


def load_releases(path=RELEASES_PATH):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def render_release(releases, admin, button=False):
    """The note about a new major version, for everybody; for admins also the
    way to install it and an upgrade that failed."""
    notes = []
    major = releases.get("major") or {}
    if re.fullmatch(r"v\d+\.\d+\.\d+", major.get("tag", "")):
        tag = major["tag"]
        link = ""
        if major.get("url", "").startswith("https://"):
            link = (' <a href="%s" target="_blank" rel="noopener">What is new</a>' % html_escape(major["url"]))
        notes.append("<p>Version <strong>%s</strong> of the home server is available%s.%s</p>" % (
            tag, "" if admin else "; an administrator can install it", link))
        if admin:
            notes.append(UPGRADE_BUTTON % (tag, tag) if button else
                         "<p>To install it, run on the server: <code>homeserver.sh upgrade --major</code></p>")
    run = releases.get("run") or {}
    # The button shows a failed major upgrade itself.
    if admin and run.get("state") == "failed" and not (run.get("major") and major and button):
        notes.append("<p><strong>The upgrade to %s failed.</strong> %s</p>" % (
            html_escape(run.get("release", "")), html_escape(run.get("message", ""))))
    if not notes:
        return ""
    return '<section class="release">%s</section>' % "".join(notes)


def render_status_badge(running, next_run=None):
    """Three-state badge:
      Running   — at least one container is up
      Scheduled — no containers, but a systemd timer is armed
                  (oneshot+timer services like backup)
      Stopped   — neither
    """
    if running:
        return '<span class="badge running">Running</span>'
    if next_run:
        return '<span class="badge scheduled">Scheduled</span>'
    return '<span class="badge stopped">Stopped</span>'


def render_update_badge(state):
    if state is True:
        return '<span class="badge update">Update available</span>'
    if state is False:
        return '<span class="badge current">Up to date</span>'
    return '<span class="badge unknown">Unknown</span>'


def render_volumes_cell(volumes):
    return "".join("<span>%s (%s)</span>" % (html_escape(v["name"]), html_escape(format_size(v.get("size"))))
                   for v in volumes) or "—"


# For services whose meta/install.yml has no icon: a house. 32x32, lines only.
DEFAULT_ICON = "M5 15 16 5l11 10M8 13v14h16V13M13 27v-8h6v8"


def render_icon(path):
    if not re.fullmatch(r"[MmLlHhVvCcSsQqTtAaZz0-9 ,.\-]+", path or ""):
        path = DEFAULT_ICON
    return '<svg viewBox="0 0 32 32" aria-hidden="true"><path d="%s"/></svg>' % path


def render_link(url, content):
    return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (html_escape(url), content)


def render_card(name, text="", icon="", state="", urls=()):
    """With one address the whole card opens it, with several they are listed."""
    urls = list(urls)
    title = html_escape(name)
    links = ""
    if len(urls) == 1:
        title = render_link(urls[0]["url"], title)
    else:
        links = "".join(render_link(u["url"], html_escape(u["label"])) for u in urls)
    return "<li><div class=\"name\">%s<h3>%s</h3>%s</div>%s%s</li>" % (
        render_icon(icon), title,
        '<span class="quiet">%s</span>' % html_escape(text) if text else "",
        '<div class="state">%s</div>' % state if state else "",
        '<div class="open">%s</div>' % links if links else "")


def render_service_card(svc, admin):
    """A service as admins see it, or only its links and whether it runs."""
    state = render_status_badge(svc.get("running"), next_run=svc.get("next_run"))
    if admin:
        for text, value in (("Last backup", svc.get("last_backup")), ("Next run", svc.get("next_run"))):
            if value:
                state += '<span class="quiet">%s %s</span>' % (text, html_escape(value[:16]))
        # No user or no meta file: somebody has to fix that.
        if svc.get("warn"):
            state += '<span class="badge warn">%s</span>' % html_escape(svc["warn"])
    return render_card(svc["name"], svc.get("text"), svc.get("icon"), state,
                       [u for u in svc["urls"] if admin or not u["admin_only"]])


def render_cards(title, cards):
    heading = "<h2>%s</h2>" % title if title else ""
    return '<section class="block">%s<ul class="cards">%s</ul></section>' % (heading, "".join(cards)) if cards else ""


def short_image(image):
    """An image pinned by its checksum, with the start of the checksum."""
    return re.sub(r"(@sha256:[0-9a-f]{12})[0-9a-f]+$", r"\1…", image or "—")


def render_containers(services):
    rows = "".join(
        '<tr><th scope="row">%s</th><td data-label="Image">%s<span class="quiet">%s</span></td>'
        '<td data-label="Updates">%s</td><td data-label="Volumes" class="quiet">%s</td></tr>' % (
            html_escape(ct["name"]), html_escape(short_image(ct["image"])), html_escape(format_date(ct.get("created"))),
            render_update_badge(ct.get("update_available")), render_volumes_cell(ct.get("volumes", [])))
        for svc in services for ct in svc.get("containers", []))
    return ('<section class="block"><h2>Containers</h2><table><thead><tr>'
            '<th scope="col">Container</th><th scope="col">Image</th><th scope="col">Updates</th>'
            '<th scope="col">Volumes</th></tr></thead><tbody>%s</tbody></table></section>' % rows if rows else "")


def external_links(entries, caddy_domain, admin_subdomains=()):
    """Links to other devices (external_services in the config file). With a
    subdomain the link goes through Caddy, else straight to the device."""
    links = []
    for entry in entries:
        url = entry["url"]
        if entry.get("subdomain"):
            parts = urlsplit(url)
            url = urlunsplit(("https", f"{entry['subdomain']}.{caddy_domain}",
                              parts.path, parts.query, parts.fragment))
            admin_only = entry["subdomain"] in admin_subdomains
        else:
            admin_only = entry.get("admin_only", False)
        links.append({"name": entry["name"], "url": url, "admin_only": admin_only})
    return links


def render_other_devices(links):
    return render_cards("Other devices", [
        render_card(link["name"], urls=[{"url": link["url"], "label": "Open"}]) for link in links])


def render_user_page(services, generated_at, links, logout_url="", releases=None):
    """The page for accounts that are not admins: links they may open, and
    whether the service runs. No containers, versions or volumes."""
    return render_page([
        render_release(releases or {}, admin=False),
        render_cards("", [render_service_card(s, admin=False) for s in services
                              if any(not u["admin_only"] for u in s["urls"])]),
        render_other_devices([link for link in links if not link["admin_only"]])],
        generated_at, "user", logout_url)


def render_dashboard(services, generated_at, links=(), logout_url="", accounts_form=False, releases=None,
                     backup=""):
    return render_page([
        render_release(releases or {}, admin=True, button=accounts_form),
        render_cards("", [render_service_card(s, admin=True) for s in services]),
        render_other_devices(links),
        backup,
        render_containers(services),
        ACCOUNTS_FORM if accounts_form else ""],
        generated_at, "admin", logout_url)


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Home Server Dashboard</title>
<link rel="icon" href="/brand/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/brand/icon-180.png">
<link rel="stylesheet" href="/brand/dashboard.css">
</head>
<body data-view="%s">
<header><h1><img src="/brand/icon.svg" alt="" width="56" height="56">Home Server</h1>%s</header>
<main>
%s
<p class="footer">Generated: %s</p>
</main>
</body>
</html>
"""


def render_page(parts, generated_at, view, logout_url=""):
    logout = '<a href="%s">Sign out</a>' % html_escape(logout_url) if logout_url else ""
    return PAGE % (view, logout, "\n".join(part for part in parts if part), html_escape(generated_at))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument(
        "--config",
        default=os.environ.get("HOMESERVER_DASHBOARD_CONFIG", DEFAULT_CONFIG),
        help="Host data written by the dashboard role (default: %(default)s)",
    )
    p.add_argument(
        "--roles-dir",
        default=os.environ.get("HOMESERVER_ROLES_DIR", DEFAULT_ROLES_DIR),
        help="Path to roles/ (default: %(default)s)",
    )
    p.add_argument(
        "--output-dir", default=OUTPUT_DIR,
        help="Where to write index.html (default: %(default)s)",
    )
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    state = load_state(STATE_PATH)
    last_known = state.get("update_status", {}) or {}

    inventory = load_host_config(args.config)
    if not (inventory["platform_services"] or inventory["apps"]):
        print("ERROR: no services in %s — nothing to render." % args.config, file=sys.stderr)
        return 1

    specs = build_service_specs(inventory, args.roles_dir)
    nas_host_display = inventory["nas_host_display"]

    backup_status = load_backup_status(BACKUP_STATUS)
    services = [
        gather_service(spec, last_known, backup_status, nas_host_display)
        for spec in specs
    ]

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    links = external_links(inventory["external_services"], inventory["caddy_domain"],
                           inventory["admin_subdomains"])

    logout_url = ("https://auth.%s/logout" % inventory["caddy_domain"]
                  if "authelia" in inventory["platform_services"] else "")
    releases = load_releases()
    backup = ""
    if "backup" in inventory["platform_services"]:
        names = {spec["id"]: spec["name"] for spec in specs}
        backup = render_backup(backup_status, names, backup_is_active(),
                               get_timer_next_run(None, "home-server-backup.timer", rootful=True),
                               inventory["accounts_form"])
    out = os.path.join(args.output_dir, "index.html")
    user_out = os.path.join(args.output_dir, "user", "index.html")
    os.makedirs(os.path.dirname(user_out), exist_ok=True)
    for path, html in ((out, render_dashboard(services, generated_at, links, logout_url,
                                             inventory["accounts_form"], releases, backup)),
                       (user_out, render_user_page(services, generated_at, links, logout_url, releases))):
        with open(path, "w") as f:
            f.write(html)

    state["update_status"] = last_known
    save_state(STATE_PATH, state)

    print("Dashboard generated: %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
