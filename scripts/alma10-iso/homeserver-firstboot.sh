#!/usr/bin/env bash
# home-server first boot — installed as /usr/local/bin/homeserver-firstboot by
# the kickstart and run once by homeserver-firstboot.service as the admin user.
#
# Turns ~/.config/homeserver/config.yml (written by the kickstart) into a
# local inventory overlay and runs `homeserver.sh install -y` unattended.
# On success the plaintext config and every installer copy of it are removed;
# all secrets then live vault-encrypted in ~/home-server-private/.
#
# Re-run after a failure: sudo systemctl restart homeserver-firstboot
set -euo pipefail

CFG="$HOME/.config/homeserver/config.yml"
DONE=/var/lib/homeserver/firstboot.done
OVERLAY="$HOME/home-server-private"
LOG="$HOME/homeserver-firstboot.log"
REPO_RAW="https://raw.githubusercontent.com/luckynrslevin/home-server"

exec > >(tee -a "$LOG") 2>&1
echo "==> $(date -Is) homeserver-firstboot"
die() { echo "ERROR: $*" >&2; exit 1; }

[[ -e "$DONE" ]] && { echo "already done ($DONE)"; exit 0; }
[[ -r "$CFG" ]] || die "$CFG missing — nothing to install"

export XDG_RUNTIME_DIR="/run/user/$(id -u)"
for _ in $(seq 60); do [[ -d "$XDG_RUNTIME_DIR" ]] && break; sleep 2; done

cfg() { python3 - "$CFG" "$1" <<'PY'
import sys, yaml
v = (yaml.safe_load(open(sys.argv[1])) or {}).get(sys.argv[2])
print("" if v is None else v)
PY
}
HOST="$(cfg install_hostname)"
USER_NAME="$(id -un)"
REF="$(cfg home_server_release)"; REF="${REF:-main}"
[[ -n "$HOST" ]] || die "install_hostname missing in $CFG"

echo "==> waiting for network"
for i in $(seq 90); do
    curl -fsS -o /dev/null --max-time 10 "$REPO_RAW/$REF/README.md" && break
    [[ $i -eq 90 ]] && die "GitHub not reachable (or release '$REF' does not exist)"
    sleep 10
done

# The minimal install lacks git and openssl (homeserver.sh would add them later,
# but the overlay below needs them first).
need=(); for t in git openssl; do command -v "$t" >/dev/null || need+=("$t"); done
[[ ${#need[@]} -eq 0 ]] || sudo dnf -y install "${need[@]}"

# ------------------------------------------------------------------ overlay
echo "==> staging local inventory in $OVERLAY"
HV="$OVERLAY/inventory/host_vars/$HOST"
mkdir -p "$HV"
chmod 700 "$OVERLAY"
[[ -d "$OVERLAY/.git" ]] || git init -q "$OVERLAY"
grep -qxF 'inventory/host_vars/*/00-config.yml' "$OVERLAY/.gitignore" 2>/dev/null \
    || echo 'inventory/host_vars/*/00-config.yml' >>"$OVERLAY/.gitignore"
if [[ ! -s "$OVERLAY/vault.pw" ]]; then
    ( umask 077; openssl rand -base64 32 | tr -d '\n' >"$OVERLAY/vault.pw" )
    chmod 400 "$OVERLAY/vault.pw"
fi
[[ -s "$OVERLAY/inventory/hosts.yml" ]] || cat >"$OVERLAY/inventory/hosts.yml" <<EOF
all:
  children:
    homeservers:
      hosts:
        $HOST:
          ansible_host: 127.0.0.1
          ansible_connection: local
          ansible_user: $USER_NAME
EOF
# Seed: the config minus OS-install keys. homeserver.sh reads it as the
# "existing inventory" and writes the regular (vault-encrypted) split files.
python3 - "$CFG" "$HV/00-config.yml" <<'PY'
import os, sys, yaml
cfg = yaml.safe_load(open(sys.argv[1])) or {}
seed = {k: v for k, v in cfg.items() if not k.startswith("install_")}
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("# Temporary seed from the host config — removed after the first-boot install.\n")
    yaml.safe_dump(seed, f, sort_keys=False, default_flow_style=False, width=1000)
PY

# ------------------------------------------------------------------ install
echo "==> homeserver.sh install ($REF)"
curl -fsSL "$REPO_RAW/$REF/homeserver.sh" -o "$HOME/homeserver.sh"
bash "$HOME/homeserver.sh" install -y -r "$REF" -h "$HOST" </dev/null

# ------------------------------------------------------------------ clean up
export PATH="$HOME/.local/bin:$PATH"   # ansible-vault, if homeserver.sh used pip
echo "==> moving seed values homeserver.sh did not write into 20-extras.yml (vault-encrypted)"
python3 - "$HV" "$OVERLAY/vault.pw" <<'PY'
import glob, os, subprocess, sys, yaml
hv, pw = sys.argv[1], sys.argv[2]
class L(yaml.SafeLoader): pass
L.add_multi_constructor("!", lambda loader, tag, node: None)
seed = yaml.safe_load(open(os.path.join(hv, "00-config.yml"))) or {}
known = set()
for f in glob.glob(os.path.join(hv, "**", "*.yml"), recursive=True):
    if os.path.basename(f) != "00-config.yml":
        known.update((yaml.load(open(f), Loader=L) or {}).keys())
left = {k: v for k, v in seed.items() if k not in known}
if left:
    out = ["", "# --- imported from the host config by homeserver-firstboot ---"]
    for k, v in left.items():
        if isinstance(v, str):
            r = subprocess.run(["ansible-vault", "encrypt_string", "--vault-password-file", pw,
                                "--stdin-name", k], input=v,
                               capture_output=True, text=True, check=True)
            out.append(r.stdout.rstrip())
        else:
            out.append(yaml.safe_dump({k: v}, default_flow_style=False).rstrip())
        print("    " + k)
    with open(os.path.join(hv, "20-extras.yml"), "a") as f:
        f.write("\n".join(out) + "\n")
PY
rm -f "$HV/00-config.yml"

echo "==> removing installer copies of the host config"
first_b64="$(head -c 57 "$CFG" | base64 -w0)"
sudo grep -rlsF -e "$first_b64" -e "HSKS" /root /var/log/anaconda /tmp 2>/dev/null \
    | xargs -r sudo shred -u || true
shred -u "$CFG"
rm -f "$HOME/homeserver.sh"
sudo rm -f /etc/issue.d/50-homeserver.issue
echo 'home-server installed. Inventory: ~/home-server-private (vault password: vault.pw)' \
    | sudo tee /etc/motd.d/homeserver >/dev/null
touch "$DONE"
echo "==> $(date -Is) first boot finished"
