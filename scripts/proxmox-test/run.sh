#!/usr/bin/env bash
# End-to-end test of the unattended install on a disposable Proxmox VM:
# build ISO -> upload -> recreate VM -> wait for first boot -> run verify tags
# -> check DNS and every web UI from this machine -> reboot and check again.
# The ISO (it contains all secrets) is deleted on Proxmox and locally on exit,
# whether the test passed or not. The VM is kept for inspection.
#
#   run.sh [-r <release-or-branch>] [-i <source.iso>]
#
#   -r   override home_server_release from the test config
#   -i   AlmaLinux 10 x86_64_v2 minimal ISO (default: newest in ~/Downloads)
#
# Credentials and test config are read from $PVE_CONF_DIR
# (default ~/.config/claude-proxmox): pve.env, auth.header, ca.pem, testvm.yml,
# id_ed25519. Only VMs in the pool $PVE_POOL are touched. Setup: README.md.
set -euo pipefail
umask 077

CONF_DIR="${PVE_CONF_DIR:-$HOME/.config/claude-proxmox}"
# shellcheck disable=SC1091
[[ ! -r "$CONF_DIR/pve.env" ]] || source "$CONF_DIR/pve.env"
NODE="${PVE_NODE:-}"
POOL="${PVE_POOL:-claude-test}"
ISO_STORE="${PVE_ISO_STORE:-claude-iso}"
DISK_STORE="${PVE_DISK_STORE:-local-lvm}"
DISK_GB="${PVE_DISK_GB:-64}"
CORES="${PVE_CORES:-2}"
TIMEOUT_MIN="${TIMEOUT_MIN:-90}"

HERE="$(cd "$(dirname "$0")" && pwd)"
BUILD="$HERE/../alma10-iso/build-iso.sh"

die() { echo "ERROR: $*" >&2; exit 1; }
log() { echo "==> $(date +%H:%M:%S) $*"; }
[[ -n "${PVE_URL:-}" && -n "$NODE" ]] || die "set PVE_URL and PVE_NODE in $CONF_DIR/pve.env"
[[ "$DISK_GB" =~ ^[1-9][0-9]+$ ]] || die "PVE_DISK_GB must be a number of GiB"
[[ "$CORES" =~ ^[1-9][0-9]*$ ]] || die "PVE_CORES must be a number"

REF="" SRC_ISO=""
while getopts "r:i:h" opt; do
  case "$opt" in
    r) REF="$OPTARG" ;;
    i) SRC_ISO="$OPTARG" ;;
    *) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
  esac
done
if [[ -z "$SRC_ISO" ]]; then
  SRC_ISO="$(ls -1t "$HOME"/Downloads/AlmaLinux-10*x86_64_v2-minimal.iso 2>/dev/null | head -1 || true)"
fi
[[ -f "$SRC_ISO" ]] || die "source ISO not found"
for f in auth.header ca.pem testvm.yml id_ed25519; do
  [[ -r "$CONF_DIR/$f" ]] || die "missing $CONF_DIR/$f"
done
for c in curl jq python3 ssh ssh-keygen xorriso openssl getent ansible-vault; do command -v "$c" >/dev/null || die "missing: $c"; done

CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/claude-proxmox-test"
RESULTS="$CACHE/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$RESULTS"
WORK="$(mktemp -d "$CACHE/.work-XXXXXX")"
ISO_NAME="claude-e2e-$(date +%Y%m%d-%H%M%S).iso"
VMID="" UPLOADED=0 SSH_REACHED=0

# ------------------------------------------------------------------ helpers
api() { # api <METHOD> <path> [curl args...]
  local method="$1" path="$2"; shift 2
  curl -sS --fail-with-body --cacert "$CONF_DIR/ca.pem" -H @"$CONF_DIR/auth.header" \
    -X "$method" "$@" "$PVE_URL/api2/json$path"
}
task_wait() { # task_wait <response-with-UPID>
  local upid st
  upid="$(jq -r '.data // empty' <<<"$1")"
  [[ "$upid" == UPID:* ]] || return 0
  for _ in $(seq 300); do
    st="$(api GET "/nodes/$NODE/tasks/$upid/status")"
    if [[ "$(jq -r .data.status <<<"$st")" == stopped ]]; then
      [[ "$(jq -r .data.exitstatus <<<"$st")" =~ ^(OK|WARNINGS) ]] && return 0
      echo "Proxmox task failed: $(jq -r .data.exitstatus <<<"$st")" >&2; return 1
    fi
    sleep 2
  done
  echo "Proxmox task timed out: $upid" >&2; return 1
}
# Start a Proxmox task and wait for it; fails if the API call itself fails.
task() {
  local resp
  resp="$(api "$@")" || { echo "Proxmox API $1 $2 failed: $resp" >&2; return 1; }
  task_wait "$resp"
}
vm_status() { api GET "/nodes/$NODE/qemu/$1/status/current" | jq -r .data.status; }
vm_stop() {
  [[ "$(vm_status "$1")" == stopped ]] || task POST "/nodes/$NODE/qemu/$1/status/stop"
}
# Replace every secret value of the test config before anything is shown or kept.
redact() {
  python3 -I -c '
import re, sys, yaml
c = yaml.safe_load(open(sys.argv[1])) or {}
pairs = list(c.items()) + [p for u in c.get("sso_users") or [] for p in u.items()]
secrets = sorted((str(v) for k, v in pairs
                  if re.search("password|token|secret|_key$|jwk", k) and len(str(v)) >= 4
                  for v in str(v).splitlines() if len(v.strip()) >= 4),
                 key=len, reverse=True)
for line in sys.stdin:
    for s in secrets:
        line = line.replace(s, "***")
    sys.stdout.write(line)
    sys.stdout.flush()
' "$CONF_DIR/testvm.yml"
}

cleanup() {
  local rc=$? vol="$ISO_STORE:iso/$ISO_NAME"
  set +e
  trap '' INT TERM
  log "cleanup"
  if [[ -n "$VMID" ]]; then
    # Without SSH the installer may still be reading the ISO: stop first.
    [[ $SSH_REACHED -eq 1 ]] || vm_stop "$VMID"
    api PUT "/nodes/$NODE/qemu/$VMID/config" --data-urlencode "ide2=none,media=cdrom" >/dev/null \
      || echo "WARNING: could not eject the ISO from VM $VMID" >&2
  fi
  if [[ $UPLOADED -eq 1 ]]; then
    task DELETE "/nodes/$NODE/storage/$ISO_STORE/content/$vol"
    if api GET "/nodes/$NODE/storage/$ISO_STORE/content" \
         | jq -e --arg v "$vol" '.data | all(.volid != $v)' >/dev/null; then
      log "ISO deleted on Proxmox"
    else
      echo "WARNING: DELETE THE ISO BY HAND (contains secrets): $vol" >&2; rc=1
    fi
  fi
  rm -rf "$WORK"
  [[ ! -e "$WORK" ]] && log "local ISO deleted" || { echo "WARNING: could not delete $WORK" >&2; rc=1; }
  log "logs: $RESULTS"
  [[ $rc -eq 0 ]] && log "RESULT: PASS" || log "RESULT: FAIL (exit $rc)"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# ------------------------------------------------------------------ 1. build
cfg() { python3 -I -c 'import sys,yaml; print((yaml.safe_load(open(sys.argv[1])) or {}).get(sys.argv[2], ""))' "$WORK/testvm.yml" "$1"; }
cp "$CONF_DIR/testvm.yml" "$WORK/testvm.yml"
if [[ -n "$REF" ]]; then
  [[ "$REF" =~ ^[A-Za-z0-9._/-]+$ ]] || die "invalid release: $REF"
  sed -i "s|^home_server_release:.*|home_server_release: $REF|" "$WORK/testvm.yml"
fi
# The test logs in with its own key, so the VM is installed with that one. The
# key from testvm.yml is added as soon as SSH is up.
USER_KEY="$(cfg install_ssh_pubkey)"
ssh-keygen -lf - <<<"$USER_KEY" >/dev/null 2>&1 || die "install_ssh_pubkey in testvm.yml is not a valid public key"
TEST_KEY="$(ssh-keygen -y -P '' -f "$CONF_DIR/id_ed25519")" || die "cannot read $CONF_DIR/id_ed25519"
sed -i "s|^install_ssh_pubkey:.*|install_ssh_pubkey: $TEST_KEY|" "$WORK/testvm.yml"
[[ "$(cfg install_ssh_pubkey)" == "$TEST_KEY" ]] || die "could not set install_ssh_pubkey for the test"
HOST="$(cfg install_hostname)"
ADMIN="$(cfg install_user)"
IP="$(cfg install_ip)"
[[ -n "$HOST" && -n "$ADMIN" && -n "$IP" ]] || die "testvm.yml needs install_hostname, install_user, install_ip (static)"
log "release under test: $(cfg home_server_release)"

# A token with whitespace is a placeholder or a paste error: it breaks the
# Caddyfile, which would only show up after the whole install.
token="$(cfg caddy_acme_token)"
[[ -n "$token" && ! "$token" =~ [[:space:]] ]] \
  || die "caddy_acme_token in testvm.yml is empty or contains whitespace — put the real API token there"

# Every requested app must exist in that release, or the test would prove nothing.
for app in $(python3 -I -c 'import sys,yaml; print(*yaml.safe_load(open(sys.argv[1])).get("apps", []))' "$WORK/testvm.yml"); do
  curl -fsS -o /dev/null "https://raw.githubusercontent.com/luckynrslevin/home-server/$(cfg home_server_release)/roles/apps/$app/tasks/main.yml" \
    || die "app '$app' does not exist in release '$(cfg home_server_release)' (see -r)"
done

log "building ISO from $(basename "$SRC_ISO")"
# The host is installed from an encrypted file, as users have it.
cp "$WORK/testvm.yml" "$WORK/testvm.enc.yml"
python3 "$HERE/../config_file.py" encrypt "$WORK/testvm.enc.yml"
"$BUILD" "$WORK/testvm.enc.yml" "$SRC_ISO" -o "$WORK/$ISO_NAME" </dev/null | tee "$RESULTS/build.log"

# ------------------------------------------------------------------ 2. upload
log "uploading $ISO_NAME to $ISO_STORE"
UPLOADED=1   # set first: an aborted upload may still leave the file behind
task POST "/nodes/$NODE/storage/$ISO_STORE/upload" \
  -F content=iso -F "filename=@$WORK/$ISO_NAME"
rm -f "$WORK/$ISO_NAME"

# ------------------------------------------------------------------ 3. VM
members="$(api GET "/pools/$POOL" | jq -r --arg n "$HOST" \
  '.data.members[] | select(.type == "qemu" and .name == $n) | .vmid')"
for id in $members; do
  log "deleting old test VM $id ($HOST) from pool $POOL"
  vm_stop "$id"
  task DELETE "/nodes/$NODE/qemu/$id?purge=1&destroy-unreferenced-disks=1"
done

if ping -c2 -W1 "$IP" >/dev/null 2>&1 || timeout 3 bash -c ">/dev/tcp/$IP/22" 2>/dev/null; then
  die "$IP already answers although no test VM exists — not starting"
fi

id="$(api GET /cluster/nextid | jq -r .data)"
log "creating VM $id ($HOST)"
task POST "/nodes/$NODE/qemu" \
  --data-urlencode "vmid=$id" --data-urlencode "name=$HOST" --data-urlencode "pool=$POOL" \
  --data-urlencode "ostype=l26" --data-urlencode "machine=q35" --data-urlencode "bios=ovmf" \
  --data-urlencode "efidisk0=$DISK_STORE:1,efitype=4m,pre-enrolled-keys=0" \
  --data-urlencode "scsihw=virtio-scsi-pci" --data-urlencode "scsi0=$DISK_STORE:$DISK_GB,discard=on" \
  --data-urlencode "cpu=host" --data-urlencode "cores=$CORES" --data-urlencode "memory=8192" \
  --data-urlencode "net0=virtio,bridge=vmbr0" \
  --data-urlencode "audio0=device=AC97,driver=none" \
  --data-urlencode "ide2=$ISO_STORE:iso/$ISO_NAME,media=cdrom" \
  --data-urlencode "boot=order=scsi0;ide2"
VMID="$id"
task POST "/nodes/$NODE/qemu/$VMID/status/start"

# ------------------------------------------------------------------ 4. wait
cat >"$WORK/ssh_config" <<EOF
Host claude-e2e
  HostName $IP
  User $ADMIN
  IdentityFile $CONF_DIR/id_ed25519
  IdentitiesOnly yes
  BatchMode yes
  UserKnownHostsFile $WORK/known_hosts
  StrictHostKeyChecking accept-new
  ConnectTimeout 10
  ServerAliveInterval 30
  ServerAliveCountMax 4
  LogLevel ERROR
EOF
vssh() { ssh -F "$WORK/ssh_config" claude-e2e "$@"; }

add_user_key() {
  vssh 'read -r key; grep -qF "$(cut -d" " -f1,2 <<<"$key")" ~/.ssh/authorized_keys || printf "%s\n" "$key" >>~/.ssh/authorized_keys' <<<"$USER_KEY"
}

fetch_log() {
  vssh 'cat ~/homeserver-firstboot.log' 2>/dev/null | redact >"$RESULTS/homeserver-firstboot.log"
}
diagnose() {
  fetch_log
  # A restart removes Caddy's container and with it the ACME errors: save now.
  vssh "cd /tmp && sudo su - webproxy -c 'XDG_RUNTIME_DIR=/run/user/\$(id -u) podman logs caddy' 2>&1" \
    | redact >"$RESULTS/caddy.log" || true
  echo "----- failed ansible tasks / errors -----"
  grep -nE -B3 '^(fatal|failed):|ERROR|PLAY RECAP' "$RESULTS/homeserver-firstboot.log" | tail -60
  echo "----- last 40 log lines -----"
  tail -40 "$RESULTS/homeserver-firstboot.log"
}

log "waiting for install and first boot (timeout ${TIMEOUT_MIN} min)"
deadline=$((SECONDS + TIMEOUT_MIN * 60)) inactive=0 last=""
while :; do
  if state="$(vssh 'if [ -e /var/lib/homeserver/firstboot.done ]; then echo done
                    else systemctl is-active homeserver-firstboot; true; fi' 2>/dev/null)"; then
    if [[ $SSH_REACHED -eq 0 ]]; then
      log "SSH is up"
      add_user_key || die "could not add the key from testvm.yml"
    fi
    SSH_REACHED=1
    case "$state" in
      done) break ;;
      failed) diagnose; die "homeserver-firstboot failed" ;;
      inactive) inactive=$((inactive + 1))
                [[ $inactive -lt 10 ]] || { diagnose; die "homeserver-firstboot is not running and not done"; } ;;
      *) inactive=0 ;;
    esac
    step="$(vssh 'grep -E "Step [0-9]/7|^PLAY |^TASK " ~/homeserver-firstboot.log | tail -1' 2>/dev/null | redact | cut -c1-100 || true)"
    [[ "$step" == "$last" ]] || log "firstboot: $step"
    last="$step"
  fi
  if (( SECONDS >= deadline )); then
    if [[ $SSH_REACHED -eq 1 ]]; then diagnose; else echo "VM status: $(vm_status "$VMID"); no SSH — check the VM console" >&2; fi
    die "timeout after ${TIMEOUT_MIN} min"
  fi
  sleep 30
done
log "first boot finished"
fetch_log

# ------------------------------------------------------------------ 5. verify
log "running verify tags on the VM"
# The host must run from its one config file, and applying it again must work.
vssh 'grep -qx "inventory = inventory/config.py" ~/home-server/ansible.cfg' \
  || die "ansible.cfg does not use the config file inventory"
[[ "$(vssh 'stat -c %a ~/.config/homeserver/config.yml')" == 600 ]] \
  || die "stored config file is missing or not mode 600"
[[ "$(vssh 'stat -c %a ~/.config/homeserver/config.yml.key')" == 600 ]] \
  || die "password file of the config is missing or not mode 600"
vssh 'head -c 15 ~/.config/homeserver/config.yml | grep -q ANSIBLE_VAULT' \
  || die "stored config file is not encrypted"
log "applying the stored config again"
vssh "bash ~/home-server/homeserver.sh apply" 2>&1 | redact >"$RESULTS/apply.log" \
  || { tail -40 "$RESULTS/apply.log" >&2; die "second apply failed"; }
run_verify() { # run_verify <log name>
  local svc
  # Skipped tasks (roles that are not deployed) are hidden: what is listed ran.
  vssh "cd ~/home-server && ANSIBLE_DISPLAY_SKIPPED_HOSTS=false PATH=\$HOME/.local/bin:\$PATH ansible-playbook playbooks/site.yml --limit $HOST --tags verify" 2>&1 \
    | redact | tee "$RESULTS/$1.log"
  for svc in $(python3 -I -c 'import sys,yaml; c=yaml.safe_load(open(sys.argv[1])); print(*c.get("platform_services", []), *c.get("apps", []))' "$WORK/testvm.yml"); do
    grep -q "^TASK \[$svc : " "$RESULTS/$1.log" || die "no verify task ran for '$svc'"
  done
}
run_verify verify

# ------------------------------------------------------------------ 6. from here
# DNS and web UIs as a LAN client sees them: system resolver, no --resolve.
log "checking DNS and web UIs from this machine"
DOMAIN="$(cfg caddy_domain)"
sites="$(vssh "cd /tmp && sudo su - webproxy -c 'podman exec caddy cat /etc/caddy/Caddyfile'" \
  | sed -nE 's/^([a-z0-9.-]+) \{$/\1/p')"
grep -qxF "$DOMAIN" <<<"$sites" || die "no site for the domain found in the Caddyfile"
# With the staging CA the chain is untrusted by design; the name is still checked.
insecure=()
[[ -z "$(cfg caddy_acme_ca)" ]] || insecure=(--insecure)

check_site() { # check_site <name>
  local name="$1" addrs code
  addrs="$(getent ahostsv4 "$name" | awk '{print $1}' | sort -u)"
  [[ "$addrs" == "$IP" ]] || { echo "DNS: $name -> ${addrs:-nothing}, expected $IP"; return 1; }
  # Accept: behind single sign-on only a browser request is redirected to the
  # portal (200); anything else is answered with 401.
  code="$(curl -sS -o /dev/null -L --max-time 20 "${insecure[@]}" -H 'Accept: text/html' -w '%{http_code}' "https://$name/")" \
    || { echo "HTTPS: $name not reachable"; return 1; }
  [[ "$code" == 200 ]] || { echo "HTTPS: $name answered $code"; return 1; }
  openssl s_client -connect "$name:443" -servername "$name" </dev/null 2>/dev/null \
    | openssl x509 -noout -checkhost "$name" | grep -q "does match" \
    || { echo "TLS: certificate does not match $name"; return 1; }
}
check_sites() {
  local name msg try failed=0
  for name in $sites; do
    for try in $(seq 6); do
      if msg="$(check_site "$name" 2>&1)"; then log "ok: https://$name/"; break; fi
      if [[ $try -eq 6 ]]; then echo "$msg" >&2; failed=1; else sleep 15; fi
    done
  done
  [[ $failed -eq 0 ]] || die "web UI check failed"
}
check_sites

# ------------------------------------------------------------------ 7. reboot
# Everything must come back by itself, e.g. after a power failure.
log "rebooting the VM"
boot_id() { vssh 'cat /proc/sys/kernel/random/boot_id' 2>/dev/null; }
old_boot="$(boot_id)"
[[ -n "$old_boot" ]] || die "could not read the boot ID"
vssh 'sudo systemd-run --quiet --on-active=2 systemctl reboot'
deadline=$((SECONDS + 300))
until new_boot="$(boot_id)" && [[ -n "$new_boot" && "$new_boot" != "$old_boot" ]]; do
  (( SECONDS < deadline )) || die "no SSH 5 minutes after the reboot — check the VM console"
  sleep 5
done
state="$(vssh 'timeout 300 systemctl is-system-running --wait' || true)"
log "system state after the reboot: ${state:-unknown}"
if [[ "$state" != running ]]; then
  vssh 'systemctl --failed --no-legend --plain' >&2 || true
  die "the system did not start cleanly"
fi
run_verify verify-reboot
check_sites
