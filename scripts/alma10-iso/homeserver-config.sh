#!/usr/bin/env bash
# Create or update the single config file for one home server host.
#
#   scripts/alma10-iso/homeserver-config.sh <host>.yml
#
# The file holds everything needed to rebuild the host from scratch:
# OS-install settings (install_*), services, DNS/TLS, SMTP and ALL
# secrets. It is encrypted with ansible-vault; its password is written to
# <host>.yml.key. Keep both in your password manager — not in git.
#
# Re-running on an existing file offers every current value as the
# default; for existing secrets you choose keep (default) or regenerate.
# Secrets and per-service settings come from roles/*/*/meta/install.yml,
# so new roles are picked up automatically.
#
# Requires: python3 with PyYAML, openssl and ansible-vault
#           (Debian/Mint: sudo apt install python3-yaml ansible-core)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"

if [[ $# -ne 1 || "$1" == -h || "$1" == --help ]]; then
    sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
fi
for cmd in python3 openssl ansible-vault; do
    command -v "$cmd" >/dev/null \
        || { echo "ERROR: $cmd missing (Debian/Mint: sudo apt install python3-yaml openssl ansible-core)" >&2; exit 1; }
done
python3 -c 'import yaml' 2>/dev/null \
    || { echo "ERROR: PyYAML missing (sudo apt install python3-yaml)" >&2; exit 1; }
[[ -d "$REPO/roles" ]] || { echo "ERROR: run from a home-server checkout ($REPO/roles missing)" >&2; exit 1; }

PY=$(cat <<'PYEOF'
import getpass, glob, ipaddress, os, re, socket, struct, subprocess, sys, urllib.request
import yaml

repo, path = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(repo, "scripts"))
from accounts import email_problem, name_problem, password_problem
import config_file
old = {}
if os.path.exists(path):
    try:
        old = yaml.safe_load(config_file.read(path)) or {}
    except config_file.ConfigError as error:
        sys.exit(f"ERROR: {error}")
    print(f"Updating {path} — press Enter to keep the value in [brackets].\n")
else:
    print(f"Creating {path}\n")
new = {}

def section(title):
    print(f"\n--- {title} ---")

def ask(key, prompt, default="", pattern=None, store=True):
    cur = old.get(key, default)
    cur = "" if cur is None else str(cur)
    while True:
        val = input(f"{prompt} [{cur}]: ").strip() or cur
        if pattern is None or re.fullmatch(pattern, val):
            break
        print(f"  invalid value, expected: {pattern}")
    if store:
        new[key] = val
    return val

def yes(prompt, default):
    d = "Y/n" if default else "y/N"
    a = input(f"{prompt} [{d}]: ").strip().lower()
    return default if not a else a.startswith(("y", "j"))

def hidden(prompt, confirm=False):
    while True:
        v = getpass.getpass(f"{prompt}: ")
        if not v:
            print("  empty — try again"); continue
        if confirm and getpass.getpass("  repeat: ") != v:
            print("  values differ — try again"); continue
        return v

def ask_secret(key, prompt, confirm=False):
    """Value typed by the user (token, password). Keep existing on Enter.
    API tokens never contain whitespace (passwords may)."""
    cur = old.get(key)
    while True:
        if cur:
            v = getpass.getpass(f"{prompt} [Enter = keep existing]: ") or str(cur)
        else:
            v = hidden(prompt, confirm)
        if key.endswith("_token"):
            v = v.strip()
            if not v or any(c.isspace() for c in v):
                print("  a token must not contain spaces — paste the API token itself")
                cur = None
                continue
        new[key] = v
        return

def generate(cmd):
    out = subprocess.run(cmd, shell=True, check=True, capture_output=True, text=True).stdout
    return out.strip("\n")

def detect_route():
    try:
        out = subprocess.run(["ip", "-4", "route", "show", "default"], capture_output=True, text=True).stdout
        gw = out.split()[2]
        dev = out.split("dev")[1].split()[0]
        addr = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", dev], capture_output=True, text=True).stdout.split()[3]
        return str(ipaddress.ip_interface(addr).network), gw
    except Exception:
        return "", ""

def outbound_dns_blocked():
    q = struct.pack(">HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
    q += b"".join(bytes([len(p)]) + p.encode() for p in "example.com".split(".")) + b"\x00"
    q += struct.pack(">HH", 1, 1)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3)
        s.sendto(q, ("9.9.9.9", 53)); data, _ = s.recvfrom(512)
        return data[:2] != b"\x12\x34"
    except Exception:
        return True

def local_tz():
    try:
        return open("/etc/timezone").read().strip()
    except Exception:
        link = os.path.realpath("/etc/localtime")
        return link.split("zoneinfo/")[-1] if "zoneinfo/" in link else "Europe/Berlin"

def has_installer(ref):
    """False for releases that predate the unattended install."""
    return subprocess.run(["git", "-C", repo, "cat-file", "-e", f"{ref}:scripts/alma10-iso/build-iso.sh"],
                          capture_output=True).returncode == 0

def default_release():
    tags = subprocess.run(["git", "-C", repo, "tag", "--list", "v*", "--sort=-v:refname"],
                          capture_output=True, text=True).stdout.split()
    return tags[0] if tags and has_installer(tags[0]) else "main"

meta = {}
for f in sorted(glob.glob(os.path.join(repo, "roles", "*", "*", "meta", "install.yml"))):
    meta[f.split(os.sep)[-3]] = yaml.safe_load(open(f)) or {}

# ------------------------------------------------------------------ host / OS
section("Host and OS installation (USB stick)")
ask("install_hostname", "Hostname", "homeserver", r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
ask("install_model", "Only install if the DMI model name contains (- = any machine)", "-",
    r"-|[A-Za-z0-9][A-Za-z0-9 ._-]{2,}")
ask("install_disk", "Target disk (auto, nvme0n1, mmcblk0, sda, ...) — WILL BE ERASED", "auto",
    r"auto|nvme\d+n\d+|mmcblk\d+|sd[a-z]|vd[a-z]")
user = ask("install_user", "Admin user", os.environ.get("USER", "admin"), r"[a-z_][a-z0-9_-]{0,30}")
if user == "root":
    sys.exit("ERROR: admin user must not be root")
if old.get("install_password_hash") and yes("Keep the existing console password?", True):
    new["install_password_hash"] = old["install_password_hash"]
else:
    pw = hidden("Console password for the admin user", confirm=True)
    new["install_password_hash"] = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=pw,
                                                  capture_output=True, text=True, check=True).stdout.strip()
default_key = ""
for k in ("id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub"):
    p = os.path.expanduser(f"~/.ssh/{k}")
    if os.path.exists(p):
        default_key = open(p).readline().strip(); break
ask("install_ssh_pubkey", "SSH public key for the admin user", default_key,
    r"(ssh-ed25519|ssh-rsa|ecdsa-\S+|sk-\S+) [A-Za-z0-9+/=]+( .*)?")
ask("install_locale", "Locale", "de_DE.UTF-8", r"[A-Za-z]{2}_[A-Z]{2}\.UTF-8")
ask("install_keymap", "Keyboard layout", "de", r"[a-z]{2}( \([a-z_]+\))?")
tz = ask("install_timezone", "Timezone", local_tz(), r"[A-Za-z_]+(/[A-Za-z_+-]+)*")
ask("install_swap_mb", "Swap size in MB", "4096", r"[1-9]\d{2,5}")
if ask("install_network", "Network (dhcp / static)", "dhcp", r"dhcp|static") == "static":
    ipv4 = r"(\d{1,3}\.){3}\d{1,3}"
    ask("install_ip", "IP address", "", ipv4)
    ask("install_netmask", "Netmask", "255.255.255.0", ipv4)
    ask("install_gateway", "Gateway", "", ipv4)
    ask("install_dns", "DNS server", new["install_gateway"], ipv4)

# ------------------------------------------------------------------ release / services
section("home-server release and services")
prev = str(old.get("home_server_release", ""))
if re.fullmatch(r"v\d+(\.\d+)*", prev) and not has_installer(prev):
    print(f"  {prev} predates the unattended install — not offered again")
    del old["home_server_release"]
ask("home_server_release", "Release tag or branch", default_release(), r"[A-Za-z0-9._/-]+")
platform = ["caddy", "dashboard"]
prev = old.get("platform_services")
if yes("Deploy technitium? (DNS server with ad blocking)", "technitium" in prev if prev is not None else True):
    platform.append("technitium")
elif "pihole" in (prev or []) and yes("Keep pihole? (predecessor of technitium)", True):
    platform.append("pihole")
for svc, label in (("backup", "Nightly backup to a NAS"),
                   ("authelia", "Single sign-on for the web UIs")):
    if yes(f"Deploy {svc}? ({label})", svc in (prev or [])):
        platform.append(svc)
new["platform_services"] = platform
installable = ["immich", "paperless-ngx", "syncthing", "shairportsync", "jellyfin"]
old_apps = old.get("apps")
apps = []
for svc in installable:
    if svc not in meta:
        continue
    default = (svc in old_apps) if old_apps is not None else svc in ("immich", "paperless-ngx")
    if yes(f"Deploy {svc}? ({meta[svc].get('display_name', svc)})", default):
        apps.append(svc)
new["apps"] = apps

if "jellyfin" in apps:
    section("Media on a NAS (Jellyfin, NFS, always read-only)")
    folders = list(old.pop("jellyfin_nas_folders", None) or [])
    for f in folders:
        print(f"  {f.get('share')} as /media/{f.get('name')}")
    if folders and not yes("Keep these?", True):
        folders = []
    while yes("Add a NAS folder?", False):
        share = ask("", "  NFS share (nas:/path)", "", r"[^\s:]+:/\S*", store=False)
        taken = {f.get("name") for f in folders} | {"music", "movies", "tv", "home-videos"}
        last = re.sub(r"[^a-z0-9_-]", "-", share.rstrip("/").split("/")[-1].lower()).strip("-_")
        while True:
            name = ask("", "  Folder name in Jellyfin (/media/<name>)", "" if last in taken else last,
                       r"[a-z0-9][a-z0-9_-]*", store=False)
            if name not in taken:
                break
            print("  this name is already used")
        folders.append({"share": share, "name": name})
    if folders:
        new["jellyfin_nas_folders"] = folders

# ------------------------------------------------------------------ DNS / TLS
section("TLS certificates (Let's Encrypt DNS-01) — see docs/DNS-Provider.md")
single = ["desec", "dode", "cloudflare", "hetzner", "duckdns"]
provider = ask("caddy_acme_provider", "DNS provider (" + ", ".join(single) + ")", "dode", "|".join(single))
if provider == "desec":
    sub = ask("caddy_acme_subdomain", "deSEC subdomain (without .dedyn.io)", "", r"[a-z0-9-]+")
    new["caddy_domain"] = f"{sub}.dedyn.io"
else:
    ask("caddy_domain", "Domain for this server (services become <name>.<domain>)", "",
        r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")
if old.get("caddy_acme_provider") not in (None, provider):
    old.pop("caddy_acme_token", None)  # token of another provider — never reuse
ask_secret("caddy_acme_token", f"{provider} API token")
staging = "https://acme-staging-v02.api.letsencrypt.org/directory"
if yes("Use Let's Encrypt STAGING (test hosts; browsers warn)?", bool(old.get("caddy_acme_ca"))):
    new["caddy_acme_ca"] = staging
    roots = old.get("caddy_acme_ca_roots")
    if not roots:
        try:
            roots = "\n".join(
                urllib.request.urlopen(f"https://letsencrypt.org/certs/staging/{name}.pem", timeout=20).read().decode().strip()
                for name in ("letsencrypt-stg-root-x1", "letsencrypt-stg-root-x2")) + "\n"
        except OSError as error:
            sys.exit(f"ERROR: cannot download the root certificates of the staging CA: {error}")
    new["caddy_acme_ca_roots"] = roots
else:
    old.pop("caddy_acme_ca_roots", None)
blocked = outbound_dns_blocked()
if yes("Skip Caddy's own DNS propagation check (needed if only the DNS service may query outside DNS)?"
       + (" — outbound DNS looks BLOCKED here" if blocked else ""),
       str(old.get("caddy_acme_propagation_timeout", "-1" if blocked else "")) == "-1"):
    new["caddy_acme_propagation_timeout"] = "-1"

# ------------------------------------------------------------------ LAN / SMTP
section("LAN and timezone")
dns = next((s for s in ("technitium", "pihole") if s in platform), None)
if dns:
    net, gw = detect_route()
    ask(f"{dns}_local_network", "LAN subnet (CIDR) of the server", net, r"(\d{1,3}\.){3}\d{1,3}/\d{1,2}")
    ask(f"{dns}_local_router", "LAN gateway / router", gw, r"(\d{1,3}\.){3}\d{1,3}")
if "paperless-ngx" in apps:
    new["paperless_time_zone"] = tz

section("Other devices on the dashboard (router, NAS, ...)")
devices = list(old.get("external_services") or [])
for d in devices:
    print(f"  {d.get('name')}: {d.get('url')}" + (f" as {d['subdomain']}.{new['caddy_domain']}" if d.get("subdomain") else ""))
if devices and not yes("Keep these?", True):
    devices = []
while yes("Add a device?", False):
    d = {"name": ask("", "  Name", "", r".+", store=False),
         "url": ask("", "  Address of its web page (http://... or https://...)", "", r"https?://[^\s/@]+(/\S*)?", store=False)}
    sub = ask("", f"  Subdomain below {new['caddy_domain']}, - = only a link", "-",
              r"-|[a-z0-9]([a-z0-9-]*[a-z0-9])?", store=False)
    if sub != "-":
        d["subdomain"] = sub
    devices.append(d)
old.pop("external_services", None)
if devices:
    new["external_services"] = devices

section("SMTP relay (password resets, notifications) — see docs/SMTP-Setup.md")
ask("smtp_host", "SMTP host", "smtp.mailbox.org")
ask("smtp_port", "SMTP port", "587", r"\d+")
smtp_user = ask("smtp_username", "SMTP username (full email)", "", r".+")
ask_secret("smtp_password", "SMTP password / app password")
ask("smtp_encryption", "Encryption (starttls / ssl)", "starttls", r"starttls|ssl")
ask("smtp_from", "From address", smtp_user, r".+@.+")

def ask_account_password(name, current):
    """Typed password, or on Enter the existing one / a generated one."""
    while True:
        v = getpass.getpass(f"Password for '{name}' [Enter = {'keep existing' if current else 'generate'}]: ")
        if not v:
            if current:
                return str(current)
            print(f"  password generated; it is in the file under sso_users")
            return generate("openssl rand -base64 18")
        wrong = password_problem(v)
        if wrong:
            print(f"  {wrong}"); continue
        if getpass.getpass("  repeat: ") != v:
            print("  values differ — try again"); continue
        return v

if "authelia" in platform:
    section("Single sign-on accounts")
    print("  'admin' manages the server and always exists. Add one account per person")
    print("  for everyday use.")
    existing = [dict(u) for u in old.get("sso_users") or []]
    accounts = []

    def ask_account(account, group):
        """E-mail and password of an account; other fields stay as they are."""
        name = account["name"]
        while True:
            email = ask("", f"  E-mail of '{name}'", account.get("email") or f"{name}@{new['caddy_domain']}",
                        store=False)
            # The local administrator of Immich is meant to be the same person as admin.
            known = {**old, "caddy_domain": new["caddy_domain"], "sso_users": accounts}
            if name == "admin":
                known["immich_admin_email"] = "-"
            wrong = email_problem(email, known)
            if not wrong:
                break
            print(f"  {wrong}")
        groups = list(account.get("groups") or [])
        account.update(email=email, password=ask_account_password(name, account.get("password")),
                       groups=groups if group is None or group in groups else groups + [group])
        accounts.append(account)

    ask_account(next((u for u in existing if u.get("name") == "admin"), {"name": "admin"}), "admins")
    others = [u for u in existing if u.get("name") and u["name"] != "admin"]
    for account in others:
        role = "administrator" if "admins" in (account.get("groups") or []) else "normal account"
        if yes(f"Keep '{account['name']}'? ({role})", True):
            ask_account(account, None)
        else:
            print("  its accounts inside the apps stay; delete them there, Jellyfin's in particular")
    while yes("Add an account?", len(accounts) == 1 and not others):
        while True:
            name = ask("", "  Login name", "", store=False).lower()
            wrong = name_problem(name, {**old, "sso_users": accounts})
            if not wrong:
                break
            print(f"  {wrong}")
        ask_account({"name": name}, "admins" if yes("  Administrator?", False) else "users")
    new["sso_users"] = accounts

# ------------------------------------------------------------------ renamed keys
# Older files use the previous names; carry the values over.
for old_key, new_key in (("pihole_api_password", "pihole_admin_password"),):
    if old_key in old and new_key not in old:
        old[new_key] = old.pop(old_key)
        print(f"  {old_key} is now called {new_key}")

# ------------------------------------------------------------------ per-service vars from meta
selected = [s for s in platform + apps if s in meta]
gen = [(s, v) for s in selected for v in (meta[s].get("inventory_vars") or []) if v.get("type") == "secret"]
keep_all = None
if any(old.get(v["name"]) for _, v in gen):
    section("Generated secrets")
    keep_all = yes("Keep ALL existing generated secrets? (n = decide one by one)", True)
for svc in selected:
    vars_ = meta[svc].get("inventory_vars") or []
    if not vars_:
        continue
    for v in vars_:
        name, typ = v["name"], v.get("type")
        if typ == "config":
            d = str(v.get("default", ""))
            if d == "host_detect:lan_subnet": d = net
            elif d == "host_detect:lan_gateway": d = gw
            elif d.startswith("host_detect:"): d = ""
            if name not in new:
                ask(name, f"[{svc}] {v.get('prompt', name)}", d)
        elif typ == "secret_prompt":
            ask_secret(name, f"[{svc}] {v.get('prompt', name)}", confirm=bool(v.get("confirm")))
        elif typ == "secret":
            if old.get(name) and (keep_all or (keep_all is False and yes(f"  keep {name}?", True))):
                new[name] = old[name]
            else:
                if old.get(name):
                    print(f"  regenerating {name}")
                new[name] = generate(v["generator"])
        elif typ == "literal":
            new[name] = v.get("value")
        # computed: rendered by homeserver.sh at install time

# keep keys this script doesn't manage (operator additions)
extra = {k: v for k, v in old.items() if k not in new}

# ------------------------------------------------------------------ write
# One section per service: a key belongs to the service whose prefix it has.
def prefixes(svc):
    own = {"paperless-ngx": ("paperless_",), "authelia": ("authelia_", "sso_"),
           "dashboard": ("dashboard_", "nas_host_")}
    return own.get(svc, (svc.replace("-", "_") + "_",))

def title(svc):
    return (meta.get(svc) or {}).get("display_name") or svc

roles = [d.split(os.sep)[-2] for d in sorted(glob.glob(os.path.join(repo, "roles", "*", "*", "")))]
deployed = platform + apps
groups = [
    ("Host and OS installation (used by build-iso.sh / kickstart)", ("install_",)),
    ("Release and services", ("home_server_release", "platform_services", "apps")),
    ("SMTP relay", ("smtp_",)),
]
groups += [(title(s), prefixes(s)) for s in deployed]
groups.append(("Links to other devices (router, NAS, ...)", ("external_services",)))
groups += [(f"{title(s)} (not in the service list)", prefixes(s)) for s in roles if s not in deployed]
done = set()
out = ["# home-server host configuration — CONTAINS ALL SECRETS. Encrypted on disk.",
       "# Never commit it. Rebuild the host with:",
       "#   scripts/alma10-iso/build-iso.sh <this file> <AlmaLinux-10-...-x86_64_v2-minimal.iso> -w /dev/sdX",
       "# Edit with scripts/alma10-iso/homeserver-config.sh <this file>.", ""]
class Dumper(yaml.SafeDumper):
    """Certificates and keys as readable blocks, one line per line."""
Dumper.add_representer(str, lambda dumper, text: dumper.represent_scalar(
    "tag:yaml.org,2002:str", text, style="|" if "\n" in text else None))
def dump(heading, keys):
    if not keys:
        return
    out.append(f"# --- {heading} ---")
    out.append(yaml.dump({k: new.get(k, extra.get(k)) for k in keys}, Dumper=Dumper, sort_keys=False,
                              default_flow_style=False, allow_unicode=True, width=1000).rstrip())
    out.append("")
for heading, starts in groups:
    keys = [k for k in [*new, *extra] if k.startswith(starts) and k not in done]
    done.update(keys); dump(heading, keys)
dump("Other values", [k for k in [*new, *extra] if k not in done])

key = config_file.new_key(path)
config_file.write(path, "\n".join(out), key)
print(f"\n==> Written: {path} (encrypted), its password: {key}")
print("==> IMPORTANT: store BOTH files in your password manager. Without the password")
print("    nobody can open the file, and the file contains all secrets of this host.")
print(f"    To read it: ansible-vault view --vault-password-file {key} {path}")
print("    Then build the stick: scripts/alma10-iso/build-iso.sh", path, "<iso> -w /dev/sdX")
PYEOF
)

exec python3 -c "$PY" "$REPO" "$1"
