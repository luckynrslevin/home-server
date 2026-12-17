#!/usr/bin/env bash
# home-server first boot — installed as /usr/local/bin/homeserver-firstboot by
# the kickstart and run once by homeserver-firstboot.service as the admin user.
#
# Runs `homeserver.sh apply` on ~/.config/homeserver/config.yml (written by the
# kickstart). The file stays there (mode 600, secrets in plaintext) for later
# applies and upgrades; the installer's other copies of it are removed.
#
# Re-run after a failure: sudo systemctl restart homeserver-firstboot
set -euo pipefail

CFG="$HOME/.config/homeserver/config.yml"
DONE=/var/lib/homeserver/firstboot.done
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

# ------------------------------------------------------------------ install
echo "==> homeserver.sh apply ($REF)"
curl -fsSL "$REPO_RAW/$REF/homeserver.sh" -o "$HOME/homeserver.sh"
bash "$HOME/homeserver.sh" apply -r "$REF" "$CFG" </dev/null

# ------------------------------------------------------------------ clean up
echo "==> removing installer copies of the host config"
first_b64="$(head -c 57 "$CFG" | base64 -w0)"
sudo grep -rlsF -e "$first_b64" -e "HSKS" /root /var/log/anaconda /tmp 2>/dev/null \
    | xargs -r sudo shred -u || true
rm -f "$HOME/homeserver.sh"
sudo rm -f /etc/issue.d/50-homeserver.issue
printf 'home-server installed from %s\nAfter changing it: ~/home-server/homeserver.sh apply\n' "$CFG" \
    | sudo tee /etc/motd.d/homeserver >/dev/null
touch "$DONE"
echo "==> $(date -Is) first boot finished"
