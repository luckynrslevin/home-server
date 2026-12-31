#!/bin/bash
# ============================================================================
# Home Server — command-line tool on the server
#
# Every host is described by one config file, kept at
# ~/.config/homeserver/config.yml, encrypted with ansible-vault; its password is
# in config.yml.key next to it (both mode 600). The file is created on a
# workstation with scripts/alma10-iso/homeserver-config.sh; the unattended
# installer copies it to the server and runs `homeserver.sh apply` on it.
# Run as the non-root sudo user, never as root.
#
#   homeserver.sh apply [<file>]      install or update from the config file
#   homeserver.sh edit                change the stored config file
#   homeserver.sh remove <svc> [--purge]
#   homeserver.sh upgrade | backup | restore | uninstall
#   homeserver.sh <svc> [<action>]    per-service helpers (roles/*/<svc>/scripts/)
# ============================================================================
set -euo pipefail

INSTALL_DIR="$HOME/home-server"
STORED="$HOME/.config/homeserver/config.yml"
STORED_KEY="$STORED.key"
_self_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &>/dev/null && pwd)

# --- Colors ---
# Only emit ANSI when the stream is a terminal, so captured output stays plain.
if [[ -t 1 ]]; then
    GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'
else
    GREEN=''; YELLOW=''; CYAN=''; BOLD=''; NC=''
fi
if [[ -t 2 ]]; then
    ERR_RED='\033[0;31m'; ERR_NC='\033[0m'
else
    ERR_RED=''; ERR_NC=''
fi

info()  { echo -e "${CYAN}==>${NC} $*"; }
ok()    { echo -e "${GREEN}==>${NC} $*"; }
warn()  { echo -e "${YELLOW}==> WARNING:${NC} $*"; }
err()   { echo -e "${ERR_RED}==> ERROR:${ERR_NC} $*" >&2; }
ask()   { echo -en "${BOLD}$*${NC} "; }

# Resolve a role directory across the platform/apps split.
# Usage: resolve_role_path <base_dir> <service>. Prints the path on
# success (returns 0); returns 1 if no matching role directory exists.
resolve_role_path() {
    local base=$1 svc=$2 p
    for p in "$base/roles/platform/$svc" "$base/roles/apps/$svc"; do
        [[ -d "$p" ]] && { printf '%s' "$p"; return 0; }
    done
    return 1
}

# Same, but resolves to the meta/install.yml file inside the role.
resolve_meta_install() {
    local base=$1 svc=$2 rp
    rp=$(resolve_role_path "$base" "$svc") || return 1
    [[ -f "$rp/meta/install.yml" ]] && { printf '%s' "$rp/meta/install.yml"; return 0; }
    return 1
}

usage() {
    cat <<'USAGE'
Usage: homeserver.sh <verb> [flags]
       homeserver.sh <service> [<action>] [args...]

Verbs:
  apply [<file>]  Install or update this host from its config file. The file
                  is stored as ~/.config/homeserver/config.yml; without a
                  file the stored copy is applied again. The password of
                  an encrypted file is taken from <file>.key, from the stored
                  one, or asked for.
  edit            Change the stored config file in an editor ($EDITOR);
                  then: homeserver.sh apply
  remove <svc> [--purge]
                  Remove a service and take it out of the stored config.
                  Data volumes are kept unless --purge.
  upgrade [--major] [--without-backup]
                  Back up, then install the newest release of the current
                  major version; --major: of the next one. The former also
                  happens every night (docs/Releases.md).
  backup          Run the backup service now.
  restore [<date>] [--with-media]
                  Restore all services from the newest NAS backup, or the
                  newest one up to that day (2026-12-20). --with-media:
                  also volumes that are left out by default.
  uninstall       Remove all containers, service users and the checkout
                  (scripts/clean-host.sh). Asks first unless -y.

Service helpers:
  Roles may ship operator helpers under roles/*/<svc>/scripts/.
  `homeserver.sh <svc>` lists them, e.g. `homeserver.sh caddy restore-certs`.

Flags:
  -r <release>  Release tag or branch for apply (stored in the config file
                afterwards, so later applies and upgrades stay on it).
  -y, --yes     Do not ask (uninstall).
  --help        This help.

To change the host (services, domain, secrets): edit the config file, keep
the master copy in your password manager up to date, then
  homeserver.sh apply <file>
USAGE
}

# --- Verb dispatch ---
#   1. A built-in verb.
#   2. A role with a scripts/ directory: run one of its helpers.
#   3. A verb of the old overlay setup: explain what replaced it.
VERB=""
SERVICE=""
case "${1:-}" in
    apply|edit|remove|upgrade|backup|restore|uninstall)
        VERB="$1"; shift ;;
    install|add|config|secret)
        err "'homeserver.sh $1' no longer exists: every host is set up from its one config file."
        case "$1" in
            install)
                err "Create the file with scripts/alma10-iso/homeserver-config.sh on a workstation, then"
                err "install unattended from the ISO (scripts/alma10-iso/README.md) or run: homeserver.sh apply <file>" ;;
            add|config)
                err "Change the config file (add the service or edit its values), then: homeserver.sh apply <file>" ;;
            secret)
                err "Secrets are in the config file: homeserver.sh edit (or your password manager)." ;;
        esac
        exit 2 ;;
    ""|--help|-\?|-H)
        usage; [[ -n "${1:-}" ]] && exit 0; exit 2 ;;
    *)
        if _svc_path=$(resolve_role_path "$_self_dir" "$1") && [[ -d "$_svc_path/scripts" ]]; then
            VERB="service"; SERVICE="$1"; shift
        else
            err "Unknown verb or service: $1"
            usage >&2
            exit 2
        fi ;;
esac

# --- Flags ---
# Service helpers parse their own arguments.
RELEASE_FLAG=""
YES_FLAG=false
PURGE=false
UPGRADE_FLAGS=()
APPLY_FILE=""
RESTORE_DATE=""
WITH_MEDIA=""
if [[ "$VERB" != "service" ]]; then
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -r)
                [[ $# -ge 2 && -n "$2" ]] || { err "-r requires a release"; exit 2; }
                RELEASE_FLAG="$2"; shift ;;
            -y|--yes) YES_FLAG=true ;;
            --purge)
                [[ "$VERB" == "remove" ]] || { err "--purge belongs to remove"; exit 2; }
                PURGE=true ;;
            --major|--without-backup)
                [[ "$VERB" == "upgrade" ]] || { err "$1 belongs to upgrade"; exit 2; }
                UPGRADE_FLAGS+=("$1") ;;
            --with-media)
                [[ "$VERB" == "restore" ]] || { err "--with-media belongs to restore"; exit 2; }
                WITH_MEDIA=true ;;
            --help|-\?) usage; exit 0 ;;
            -*) err "Unknown flag: $1"; exit 2 ;;
            *)
                case "$VERB" in
                    apply)
                        [[ -z "$APPLY_FILE" ]] || { err "apply takes one config file"; exit 2; }
                        APPLY_FILE="$1" ;;
                    remove)
                        [[ -z "$SERVICE" ]] || { err "remove takes one service"; exit 2; }
                        SERVICE="$1" ;;
                    restore)
                        [[ -z "$RESTORE_DATE" && "$1" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { err "restore takes one date like 2026-12-20"; exit 2; }
                        RESTORE_DATE="$1" ;;
                    *) err "$VERB takes no arguments: $1"; exit 2 ;;
                esac ;;
        esac
        shift
    done
    if [[ -n "$RELEASE_FLAG" && "$VERB" != "apply" ]]; then
        err "-r belongs to apply"; exit 2
    fi
    # Resolve now: later steps change the directory.
    [[ -z "$APPLY_FILE" ]] || APPLY_FILE=$(readlink -f "$APPLY_FILE")
fi

# --- Sanity checks ---
if [[ $EUID -eq 0 ]]; then
    err "Do not run this script as root. Run as your normal user (with sudo access)."
    exit 1
fi

if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    . /etc/os-release
else
    err "/etc/os-release missing — can't identify distro."
    exit 1
fi
case " ${ID:-} ${ID_LIKE:-} " in
    *" rhel "*|*" centos "*|*" fedora "*|*" almalinux "*|*" rocky "*) ;;
    *)
        err "This script supports the RHEL family (Fedora / AlmaLinux / Rocky)."
        err "  Detected: ID=${ID:-?} ID_LIKE=${ID_LIKE:-?}"
        exit 1
        ;;
esac

# Every step shells out via sudo and nothing may stop at a password prompt.
if ! sudo -n true 2>/dev/null; then
    err "This user needs passwordless sudo (NOPASSWD:ALL) to run homeserver.sh."
    exit 1
fi

# ============================================================================
# Helpers
# ============================================================================

# Packages and ansible-core. Needs /etc/os-release to be sourced.
install_prerequisites() {
    info "Installing prerequisites..."

    # pipx lives in EPEL on the RHEL family and in the base repos on Fedora.
    # EL9's system Python 3.9 caps ansible-core at 2.15, whose include_tasks
    # path resolution breaks on the Galaxy podman_quadlet role: use python3.11.
    PIPX_PYTHON_ARG=()
    if [[ "${ID:-}" =~ ^(almalinux|rocky|centos|rhel)$ ]]; then
        if [[ "${VERSION_ID%%.*}" == 9 ]]; then
            sudo dnf install -y epel-release python3.11 &>/dev/null \
                || sudo dnf install -y epel-release python3.11
            PIPX_PYTHON_ARG=(--python python3.11)
        else
            sudo dnf install -y epel-release &>/dev/null \
                || sudo dnf install -y epel-release
        fi
    fi

    sudo dnf install -y podman git openssl acl python3-pyyaml python3-ruamel-yaml pipx &>/dev/null \
        || sudo dnf install -y podman git openssl acl python3-pyyaml python3-ruamel-yaml pipx

    if ! command -v pipx &>/dev/null; then
        err "pipx not available after install — EPEL likely missing on AlmaLinux/Rocky."
        err "Try: sudo dnf install -y epel-release && sudo dnf install -y pipx"
        exit 1
    fi

    if ! command -v ansible-playbook &>/dev/null; then
        pipx install "${PIPX_PYTHON_ARG[@]}" ansible-core &>/dev/null
        # The full ansible package brings the built-in collections.
        pipx inject ansible-core ansible &>/dev/null
    fi

    # pipx installs into ~/.local/bin, which is not always on PATH yet.
    export PATH="$HOME/.local/bin:$PATH"

    if ! command -v ansible-playbook &>/dev/null; then
        err "ansible-playbook not on PATH after pipx install."
        err "Expected at $HOME/.local/bin/ansible-playbook"
        exit 1
    fi

    ok "Prerequisites installed: $(ansible-playbook --version 2>/dev/null | head -1)"
}

# A records for <domain> and *.<domain>. Reads CADDY_DOMAIN, ACME_PROVIDER,
# ACME_TOKEN, DESEC_SUBDOMAIN and SERVER_IP. Never stops for input: after
# five minutes without the records it goes on (Caddy's verify step fails
# until they exist).
setup_dns() {
    if [[ "$ACME_PROVIDER" == "desec" ]]; then
        # Writes `*.<sub>.dedyn.io` and `<sub>.dedyn.io` → SERVER_IP.
        # PATCH on the rrset collection is idempotent — safe to re-run.
        # Also clears `_acme-challenge.<sub>` TXT (issue #170: stale TXT
        # from a failed previous order). records=[] deletes the rrset.
        # Non-fatal: existing records keep working even if the token can
        # no longer be used.
        local api_body api_resp api_code
        api_body=$(cat <<JSON
[
  {"subname":"","type":"A","ttl":3600,"records":["$SERVER_IP"]},
  {"subname":"*","type":"A","ttl":3600,"records":["$SERVER_IP"]},
  {"subname":"_acme-challenge","type":"TXT","ttl":3600,"records":[]}
]
JSON
)
        api_resp=$(curl -sS -w "\n%{http_code}" -X PATCH \
            "https://desec.io/api/v1/domains/${DESEC_SUBDOMAIN}.dedyn.io/rrsets/" \
            -H "Authorization: Token $ACME_TOKEN" \
            -H "Content-Type: application/json" \
            --data-binary "$api_body" 2>&1) || true
        api_code=$(echo "$api_resp" | tail -n1)
        if [[ "$api_code" == "200" ]]; then
            ok "deSEC: ${DESEC_SUBDOMAIN}.dedyn.io and *.${DESEC_SUBDOMAIN}.dedyn.io → $SERVER_IP"
        else
            warn "deSEC API call failed (HTTP $api_code): $(echo "$api_resp" | head -n -1)"
            warn "A records were not updated. Caddy needs the same token for certificates,"
            warn "so certificate issuance will fail until the token works again."
        fi
    else
        echo
        echo "Create these two A records at $ACME_PROVIDER (once; skip if they exist):"
        echo
        printf '    %-40s A   %s\n' "$CADDY_DOMAIN" "$SERVER_IP"
        printf '    %-40s A   %s\n' "*.$CADDY_DOMAIN" "$SERVER_IP"
        echo
        echo "  Most providers want names relative to the zone, e.g. for domain"
        echo "  'home.example.com' in zone 'example.com': 'home' and '*.home'."
        echo
    fi

    local name got dns_ok attempt=0
    while true; do
        dns_ok=true
        for name in "$CADDY_DOMAIN" "dns-check.$CADDY_DOMAIN"; do
            got=$(doh_a "$name" || true)
            if [[ " $got " == *" $SERVER_IP "* ]]; then
                ok "DNS: $name → $SERVER_IP"
            else
                warn "DNS: $name → ${got:-<no A record>} (expected $SERVER_IP)"
                dns_ok=false
            fi
        done
        [[ "$dns_ok" == true ]] && break
        attempt=$((attempt + 1))
        if (( attempt >= 30 )); then
            warn "DNS records still missing after 5 min — continuing; Caddy's verify step will fail until they exist."
            break
        fi
        sleep 10
    done
}

# doh_a <name> — print the A records of <name> via DNS-over-HTTPS
# (port 443, so it works where outbound port 53 is blocked).
doh_a() {
    local name=$1 url
    for url in "https://dns.google/resolve?name=${name}&type=A" \
               "https://cloudflare-dns.com/dns-query?name=${name}&type=A"; do
        if curl -fsS --max-time 5 -H 'accept: application/dns-json' "$url" 2>/dev/null \
            | python3 -c 'import json,sys; print(" ".join(a["data"] for a in json.load(sys.stdin).get("Answer", []) if a.get("type") == 1))' 2>/dev/null; then
            return 0
        fi
    done
    return 1
}

# The config file may be encrypted (ansible-vault). These work without the
# checkout, which a first install does not have yet.
is_encrypted() { [[ "$(head -c 15 "$1")" == '$ANSIBLE_VAULT;' ]]; }

# key_of <file> — the password file of an encrypted config file (the same order
# as in scripts/config_file.py). KEY_ASKED is set if the operator typed it.
key_of() {
    local k
    for k in "${HOMESERVER_VAULT_PASSWORD_FILE:-}" "$1.key" "$KEY_ASKED" "$STORED_KEY"; do
        [[ -n "$k" && -f "$k" ]] && { readlink -f "$k"; return 0; }
    done
    return 1
}

# plain <file> — print the content of a config file.
plain() {
    if is_encrypted "$1"; then
        ansible-vault decrypt --vault-password-file "$(key_of "$1")" --output - "$1"
    else
        cat "$1"
    fi
}

# cfg <file> <key> — print a top-level value of a config file, or nothing.
cfg() {
    plain "$1" | python3 -c 'import sys,yaml; v=(yaml.safe_load(sys.stdin) or {}).get(sys.argv[1]); print("" if v is None else v)' "$2"
}

# An encrypted file needs its password before anything can be read from it.
KEY_ASKED=""
need_key() {
    local file=$1 password
    is_encrypted "$file" || return 0
    if ! plain "$file" >/dev/null 2>&1; then
        [[ -t 0 ]] || { err "No password for $file: put it in $file.key"; exit 1; }
        read -rsp "Password of the config file: " password; echo
        KEY_ASKED=$(mktemp "${XDG_RUNTIME_DIR:-/tmp}/hs-key.XXXXXX")
        trap 'rm -f "$KEY_ASKED"' EXIT
        printf '%s\n' "$password" >"$KEY_ASKED"
        HOMESERVER_VAULT_PASSWORD_FILE=$KEY_ASKED plain "$file" >/dev/null 2>&1 \
            || { err "Wrong password."; exit 1; }
        export HOMESERVER_VAULT_PASSWORD_FILE=$KEY_ASKED
    fi
}

# One change of the host at a time: by hand, at night or from the dashboard
# (scripts/accounts_worker.py takes the same lock). Held until the script ends.
lock_host() {
    mkdir -p "$HOME/.cache/home-server"
    exec 9>"$HOME/.cache/home-server/lock"
    flock -n 9 || { info "Another change of this host is running, waiting for it..."; flock 9; }
}

# apply_config [<file>]: install or update this host from its config file;
# without a file the stored copy is applied again. Callers must exit right
# after it: the checkout may replace this very script, and bash would go on
# reading the new file at the old offset.
apply_config() {
    local source="${1:-$STORED}" ref target_obj
    lock_host
    [[ -r "$source" ]] || { err "Config file not readable: $source"; exit 1; }
    source=$(readlink -f "$source")
    if [[ -e "$INSTALL_DIR/inventory/host_vars" || -L "$INSTALL_DIR/inventory/host_vars" ]]; then
        err "$INSTALL_DIR/inventory/host_vars exists (the old private-overlay setup); it would override the config file."
        err "Move this host by hand (see scripts/alma10-iso/README.md), or remove inventory/host_vars and apply again."
        exit 1
    fi
    install_prerequisites
    need_key "$source"
    ref="${RELEASE_FLAG:-$(cfg "$source" home_server_release)}"
    ref="${ref:-main}"
    cd "$HOME"
    [[ -d "$INSTALL_DIR/.git" ]] \
        || git clone --quiet https://github.com/luckynrslevin/home-server.git "$INSTALL_DIR"
    cd "$INSTALL_DIR"
    git fetch --quiet --tags origin
    if git rev-parse --verify --quiet "refs/remotes/origin/$ref" >/dev/null; then
        target_obj="origin/$ref"
    elif git rev-parse --verify --quiet "refs/tags/$ref" >/dev/null; then
        target_obj="refs/tags/$ref"
    else
        err "Release '$ref' does not exist."; exit 1
    fi
    # Look before switching: an older release must not leave the host half-way.
    git cat-file -e "$target_obj:inventory/config.py" 2>/dev/null \
        || { err "Release '$ref' cannot be installed from a config file; nothing was changed."; exit 1; }
    if is_encrypted "$source" && ! git cat-file -e "$target_obj:scripts/config_file.py" 2>/dev/null; then
        err "Release '$ref' cannot read an encrypted config file; nothing was changed."; exit 1
    fi
    if [[ "$target_obj" == origin/* ]]; then
        git checkout --quiet -B "$ref" "$target_obj"
    else
        git checkout --quiet "$target_obj"
    fi
    ok "home-server checked out at $ref"
    [[ ! -f scripts/config_file.py ]] || ! is_encrypted "$source" \
        || export HOMESERVER_VAULT_PASSWORD_FILE="$(key_of "$source")"
    python3 scripts/check_config.py "$source" \
        || { err "Complete the file with scripts/alma10-iso/homeserver-config.sh, then apply again."; exit 1; }
    if [[ "$source" != "$(readlink -f "$STORED")" ]]; then
        mkdir -p "$(dirname "$STORED")"
        # The password goes along, under the name of the stored file.
        if is_encrypted "$source" && [[ "$(key_of "$source")" != "$(readlink -f "$STORED_KEY")" ]]; then
            install -m 600 "$(key_of "$source")" "$STORED_KEY"
        fi
        install -m 600 "$source" "$STORED"
        ok "Config stored at $STORED"
    fi
    chmod 600 "$STORED"
    unset HOMESERVER_VAULT_PASSWORD_FILE
    # A plain file, from before encryption or written by hand, is encrypted here.
    if [[ -f scripts/config_file.py ]] && ! is_encrypted "$STORED"; then
        python3 scripts/config_file.py encrypt "$STORED"
        ok "Config encrypted; its password is in $STORED_KEY"
    fi
    ansible-galaxy install -r roles/requirements.yml --force >/dev/null
    write_ansible_cfg
    CADDY_DOMAIN="$(cfg "$STORED" caddy_domain)"
    ACME_PROVIDER="$(cfg "$STORED" caddy_acme_provider)"
    ACME_TOKEN="$(cfg "$STORED" caddy_acme_token)"
    DESEC_SUBDOMAIN="$(cfg "$STORED" caddy_acme_subdomain)"
    SERVER_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
    setup_dns
    info "Deploying..."
    # The config file names the new release only after it was installed.
    ansible-playbook playbooks/site.yml -e "home_server_release=$ref"
    # Containers of a fresh install are still starting when the dashboard
    # was generated during the run.
    sleep 30
    # -r is stored, so that later applies and upgrades stay on that release.
    if [[ -n "$RELEASE_FLAG" ]]; then
        python3 scripts/edit_config.py "$STORED" set home_server_release "$RELEASE_FLAG"
    fi
    # What the dashboard says about newer releases.
    [[ ! -f scripts/releases.py ]] || python3 scripts/releases.py check || true
    sudo systemctl start home-server-dashboard.service 2>/dev/null || true
    ok "Applied. https://$CADDY_DOMAIN"
}

# ansible.cfg in the checkout: the config-file inventory, no vault. The
# rewrite also covers releases whose template still names the overlay.
write_ansible_cfg() {
    sed -e 's|^inventory = .*|inventory = inventory/config.py|' \
        -e '/^vault_password_file/d' ansible.cfg.example >ansible.cfg
    grep -q '^any_unparsed_is_failed' ansible.cfg \
        || printf '\n[inventory]\n# An unreadable config must fail, not give an empty run.\nany_unparsed_is_failed = True\n' >>ansible.cfg
}

# Change the stored config file: decrypted only while the editor is open.
edit_config_file() {
    require_installed
    lock_host
    if is_encrypted "$STORED"; then
        ansible-vault edit --vault-password-file "$STORED_KEY" "$STORED"
    else
        "${EDITOR:-vi}" "$STORED"
    fi
    python3 scripts/check_config.py "$STORED" || { err "The file is incomplete; run homeserver.sh edit again."; exit 1; }
    ok "Saved. Now: homeserver.sh apply — and update the copy in your password manager."
}

# The verbs below work on an installed host.
require_installed() {
    export PATH="$HOME/.local/bin:$PATH"
    if [[ ! -d "$INSTALL_DIR/.git" || ! -r "$STORED" ]] || ! command -v ansible-playbook &>/dev/null; then
        err "This host is not installed from a config file yet. Run: homeserver.sh apply <file>"
        exit 1
    fi
    cd "$INSTALL_DIR"
    # Rewritten each time: a checkout of another release may bring an old one.
    write_ansible_cfg
}

# ============================================================================
# Verbs
# ============================================================================
case "$VERB" in
    service)
        # homeserver.sh <service> [<action>] [args...]  →  per-service helper
        scripts_dir="$(resolve_role_path "$_self_dir" "$SERVICE")/scripts"
        ACTION="${1:-}"
        if [[ -z "$ACTION" ]]; then
            echo "Helpers for $SERVICE:"
            shopt -s nullglob
            found=0
            for f in "$scripts_dir"/*; do
                [[ -f "$f" && -x "$f" ]] || continue
                name=$(basename "$f")
                # Leading underscore: internal implementation, not listed.
                [[ "$name" == _* ]] && continue
                # One-liner from the second line if it is a `# ...` comment.
                desc=$(sed -n '2{s/^#[[:space:]]*//;p;}' "$f")
                printf "  %-22s %s\n" "${name%.*}" "$desc"
                found=$((found+1))
            done
            shopt -u nullglob
            [[ $found -gt 0 ]] || echo "  (none)"
            exit 0
        fi
        shift
        # `<action>` or `<action>.<ext>`.
        helper=""
        if [[ -f "$scripts_dir/$ACTION" && -x "$scripts_dir/$ACTION" ]]; then
            helper="$scripts_dir/$ACTION"
        else
            shopt -s nullglob
            for f in "$scripts_dir/$ACTION".*; do
                if [[ -f "$f" && -x "$f" ]]; then
                    helper="$f"
                    break
                fi
            done
            shopt -u nullglob
        fi
        if [[ -z "$helper" ]]; then
            err "Unknown action '$ACTION' for service '$SERVICE'."
            err "Run \`homeserver.sh $SERVICE\` to list available helpers."
            exit 2
        fi
        # A requirements.txt next to the helpers is installed once per change.
        reqs="$scripts_dir/requirements.txt"
        if [[ -f "$reqs" ]]; then
            stamp="$HOME/.cache/home-server/helpers/${SERVICE}.deps"
            if [[ ! -f "$stamp" ]] || [[ "$reqs" -nt "$stamp" ]]; then
                info "Installing helper dependencies for $SERVICE (one-time)..."
                mkdir -p "$(dirname "$stamp")"
                if pip install --user --quiet -r "$reqs"; then
                    touch "$stamp"
                else
                    warn "pip install failed; helper may not run. See $reqs."
                fi
            fi
        fi
        export HOMESERVER_REPO_DIR="$_self_dir"
        export HOMESERVER_CONFIG="$STORED"
        exec "$helper" "$@"
        ;;
    apply)
        apply_config "$APPLY_FILE"
        exit 0
        ;;
    edit)
        edit_config_file
        exit 0
        ;;
    backup)
        # The backup is a systemd service deployed by the backup role.
        if ! systemctl list-unit-files home-server-backup.service &>/dev/null; then
            err "home-server-backup.service not installed. Add the backup service to the config file and apply."
            exit 1
        fi
        info "Triggering home-server-backup.service (waiting for completion)..."
        if sudo systemctl start --wait home-server-backup.service; then
            ok "Backup completed."
            sudo journalctl -u home-server-backup.service --since "10 minutes ago" --no-pager | tail -20
            exit 0
        else
            err "Backup failed. Check: journalctl -u home-server-backup.service"
            exit 1
        fi
        ;;
    restore)
        require_installed
        lock_host
        info "Restoring from the NAS backup..."
        exec ansible-playbook playbooks/restore.yml ${RESTORE_DATE:+-e "restore_date=$RESTORE_DATE"} \
            ${WITH_MEDIA:+-e restore_media=true}
        ;;
    upgrade)
        require_installed
        current_tag=$(cfg "$STORED" home_server_release)
        if [[ "$current_tag" =~ ^v[0-9]+\. ]]; then
            exec python3 scripts/releases.py upgrade "${UPGRADE_FLAGS[@]}"
        fi
        info "No release tag pinned (home_server_release: ${current_tag:-unset}); applying the current state of it."
        apply_config
        exit 0
        ;;
    uninstall)
        if [[ ! -f "$INSTALL_DIR/scripts/clean-host.sh" ]]; then
            err "$INSTALL_DIR/scripts/clean-host.sh not found. Cannot uninstall."
            exit 1
        fi
        if [[ "$YES_FLAG" != "true" ]]; then
            ask "Remove all containers, volumes, service users and $INSTALL_DIR? [y/N]:"
            read -r answer
            [[ "$answer" =~ ^[yY] ]] || { info "Nothing removed."; exit 0; }
        fi
        info "Running clean-host (wipes containers, users, configs)..."
        exec bash "$INSTALL_DIR/scripts/clean-host.sh"
        ;;
    remove)
        if [[ -z "$SERVICE" ]]; then
            err "Usage: homeserver.sh remove <service> [--purge]"
            exit 2
        fi
        if [[ "$SERVICE" == "caddy" ]]; then
            err "caddy is mandatory and cannot be removed."
            exit 2
        fi
        require_installed
        lock_host
        if ! META=$(resolve_meta_install "$INSTALL_DIR" "$SERVICE"); then
            err "Unknown service '$SERVICE' (no roles/{platform,apps}/$SERVICE/meta/install.yml)."
            exit 1
        fi
        if ! python3 scripts/edit_config.py "$STORED" has-service "$SERVICE"; then
            warn "$SERVICE is not deployed on this host — nothing to remove."
            exit 1
        fi
        # Service user + uid + volumes from the role's meta.
        read -r SERVICE_USER SERVICE_UID < <(python3 - "$META" <<'PY'
import sys, yaml
m = yaml.safe_load(open(sys.argv[1])) or {}
users = (m.get('side_effects') or {}).get('my_linux_users') or {}
if users:
    name, spec = next(iter(users.items()))
    print(name, (spec or {}).get('uid', ''))
else:
    print()
PY
        ) || true
        VOLUMES=$(python3 - "$META" <<'PY'
import sys, yaml
m = yaml.safe_load(open(sys.argv[1])) or {}
print(' '.join((m.get('on_remove') or {}).get('volumes_to_preserve_unless_purge') or []))
PY
        )
        # The UID in use may differ from the role default (my_linux_users_override).
        if [[ -n "${SERVICE_USER:-}" ]] && id -u "$SERVICE_USER" &>/dev/null; then
            SERVICE_UID=$(id -u "$SERVICE_USER")
        fi
        warn "Removing $SERVICE..."
        if [[ -n "${SERVICE_USER:-}" && -n "${SERVICE_UID:-}" ]]; then
            info "Stopping rootless services for user $SERVICE_USER (uid $SERVICE_UID)..."
            sudo -u "$SERVICE_USER" \
                XDG_RUNTIME_DIR=/run/user/"$SERVICE_UID" \
                DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/"$SERVICE_UID"/bus \
                systemctl --user stop '*' 2>/dev/null || true
            if [[ "$PURGE" == "true" && -n "$VOLUMES" ]]; then
                info "Purging data volumes: $VOLUMES"
                for vol in $VOLUMES; do
                    sudo -u "$SERVICE_USER" \
                        XDG_RUNTIME_DIR=/run/user/"$SERVICE_UID" \
                        podman volume rm "$vol" 2>/dev/null || true
                done
            elif [[ -n "$VOLUMES" ]]; then
                info "Preserving data volumes (use --purge to delete):"
                for vol in $VOLUMES; do
                    echo "  - $vol"
                done
            fi
            info "Removing user $SERVICE_USER..."
            sudo loginctl disable-linger "$SERVICE_USER" 2>/dev/null || true
            sudo killall -u "$SERVICE_USER" 2>/dev/null || true
            sleep 1
            # -r wipes the home dir, which holds the rootless podman volumes:
            # only with --purge, so that adding the service again finds its data.
            if [[ "$PURGE" == "true" ]]; then
                sudo userdel -r "$SERVICE_USER" 2>/dev/null || true
            else
                sudo userdel "$SERVICE_USER" 2>/dev/null || true
            fi
            sudo groupdel "$SERVICE_USER" 2>/dev/null || true
        fi
        # Users and Caddy routes follow from the service list; only the
        # service and, with --purge, its secrets leave the config file.
        PURGE_ARG=()
        [[ "$PURGE" == "true" ]] && PURGE_ARG=(--purge)
        python3 scripts/edit_config.py "$STORED" remove-service "$SERVICE" "$META" "${PURGE_ARG[@]}"
        ok "Removed $SERVICE from $STORED."
        info "Refreshing caddy + dashboard..."
        ansible-playbook playbooks/caddy.yml || warn "caddy refresh failed"
        ansible-playbook playbooks/dashboard.yml || warn "dashboard refresh failed"
        ok "$SERVICE removed."
        warn "Update your master copy of the config file: $SERVICE is gone from it."
        exit 0
        ;;
esac
