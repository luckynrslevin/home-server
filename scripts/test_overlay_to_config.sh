#!/usr/bin/env bash
# Test for scripts/overlay_to_config.py: builds a small fake overlay (own vault
# password, documentation addresses only), converts it and lets Ansible compare
# the values before and after. Needs ansible-core + PyYAML.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cd "$T"; mkdir -p inventory/host_vars/oldhost/apps; echo test-vault-pass > vault.pw
enc() { ansible-vault encrypt_string --vault-password-file vault.pw --name "$1" "$2" 2>/dev/null; }
cat > inventory/hosts.yml <<'Y'
all: {children: {homeservers: {hosts: {oldhost: {ansible_host: 192.0.2.10, ansible_user: ansible}}}}}
Y
cat > inventory/host_vars/oldhost/00-services.yml <<'Y'
os_base_hostname: oldhost
home_server_release: v2.7.1
platform_services: [caddy, dashboard, backup]
apps: [paperless-ngx, syncthing, entephoto]
Y
cat > inventory/host_vars/oldhost/01-linux-users.yml <<'Y'
my_linux_users:
  ansible: {uid: 1000, gid: 1000}
  webproxy: {uid: 1001, gid: 1001}
  paperless: {uid: 1007, gid: 1007}
  syncthg: {uid: 1003, gid: 1003}
  entephoto: {uid: 1008, gid: 1008}
Y
{ cat <<'Y'
caddy_domain: "test.example.org"
caddy_acme_subdomain: "test"
caddy_acme_provider: "desec"
caddy_reverse_proxy_services:
  - {subdomain: paperless, port: 8000, label: "Web UI"}
  - {subdomain: syncthing, port: 8384, proto: https, label: "Web UI"}
  - {subdomain: entephoto, port: 3000, label: "Photos"}
  - {subdomain: nas, port: 5001, proto: https, label: "NAS"}
Y
enc caddy_acme_token tokenvalue; } > inventory/host_vars/oldhost/10-caddy.yml
cat > inventory/host_vars/oldhost/50-backup.yml <<'Y'
backup_nas_hostname: nas
backup_nas_ip: "192.0.2.50"
backup_nas_volume: /volume1
backup_time: "02:00:00"
backup_nas_snapshot_user: homeserver-backup
backup_verify_snapshot_trigger: true
Y
{ echo 'paperless_url: "https://paperless.{{ caddy_domain }}"'
  enc paperless_secret_key abcdef; enc paperless_db_password dbpw; enc paperless_admin_password adminpw
} > inventory/host_vars/oldhost/apps/paperless-ngx.yml
echo 'entephoto_secret: x' > inventory/host_vars/oldhost/apps/entephoto.yml

fail() { echo "FAIL: $*"; exit 1; }
python3 "$REPO/scripts/overlay_to_config.py" convert inventory oldhost -o new.yml > convert.out
[[ $(stat -c %a new.yml) == 600 ]] || fail "config file is not mode 600"
! grep -qE 'tokenvalue|adminpw' convert.out || fail "convert printed a secret"
! grep -qE 'entephoto|snapshot' new.yml || fail "obsolete keys were carried over"
grep -q '^  webproxy:' new.yml || fail "old UID of webproxy not carried over"
python3 "$REPO/scripts/check_config.py" new.yml || fail "check_config rejects the converted file"
python3 "$REPO/scripts/overlay_to_config.py" check inventory oldhost new.yml | tee check.out
grep -q '^OK:' check.out || fail "values differ"
sed -i 's/^backup_time:.*/backup_time: "03:00:00"/' new.yml
python3 "$REPO/scripts/overlay_to_config.py" check inventory oldhost new.yml > check.out && fail "a changed value was not detected"
grep -q 'different value: backup_time' check.out || fail "wrong difference reported"
python3 "$REPO/scripts/overlay_to_config.py" convert inventory oldhost -o new.yml > /dev/null 2>&1 && fail "existing file overwritten"
echo "overlay_to_config: OK"
