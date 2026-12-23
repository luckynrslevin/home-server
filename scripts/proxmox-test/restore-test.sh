#!/usr/bin/env bash
# Backup and restore test: put known data into every app, back up, DELETE ALL
# APP DATA, deploy again, restore, and check that the data is back.
#
# Runs ON THE TEST VM, after run.sh, from the checkout to test:
#   scripts/proxmox-test/restore-test.sh --wipe-all-app-data
#
# The backup share is a local NFS export with squashed owners, like a NAS.
# Uses a copy of the stored config; the stored one is not changed.
# KEEP_GOING_FROM=<seed|backup|wipe|deploy|restore|check> resumes at a step.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
export PATH="$HOME/.local/bin:$PATH"
STORED="$HOME/.config/homeserver/config.yml"
W="$HOME/restore-test"
SHARE=/srv/restore-test
MARK=restore-test-marker

[[ "${1:-}" == --wipe-all-app-data ]] || { sed -n '2,11p' "$0"; exit 2; }
cfg() { python3 -c 'import sys,yaml; print(yaml.safe_load(open(sys.argv[1])).get(sys.argv[2], ""))' "$STORED" "$1"; }
# Production uses the real CA. Never delete anything there.
[[ "$(cfg caddy_acme_ca)" == *staging* ]] || { echo "Not a test host (no staging CA in the config). Refusing." >&2; exit 1; }

DOMAIN=$(cfg caddy_domain)
HOST=$(cfg install_hostname)
# The DNS server under test: user and volume.
if [[ "$(cfg platform_services)" == *technitium* ]]; then DNS=technitium DNS_VOLUME=technitium-config
else DNS=pihole DNS_VOLUME=systemd-pihole-etc; fi
mkdir -p "$W"; chmod 700 "$W"
export HOMESERVER_CONFIG="$W/config.yml"
log() { echo "==> $(date +%T) $*"; }
as() { local u=$1; shift; sudo -u "$u" XDG_RUNTIME_DIR="/run/user/$(id -u "$u")" sh -c 'cd /tmp && exec "$@"' sh "$@"; }
web() { local h=$1; shift; curl -sS --fail --insecure --max-time 60 --resolve "$h.$DOMAIN:443:127.0.0.1" "$@"; }
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

occ() { as nextcloud podman exec -u www-data nextcloud-server php occ "$@"; }
paperless() { as paperless podman exec -i -u paperless paperless-ngx python3 manage.py shell; }
immich_token() {
  python3 -c 'import json,sys; print(json.dumps({"email": "admin@" + sys.argv[1], "password": sys.stdin.read().rstrip("\n")}))' "$DOMAIN" \
    < <(cfg immich_admin_password) \
    | web photos -H 'Content-Type: application/json' -d @- "https://photos.$DOMAIN/api/auth/login" | json 'd["accessToken"]'
}
immich_assets() { web photos -H "Authorization: Bearer $(immich_token)" "https://photos.$DOMAIN/api/assets/statistics" | json 'd["images"]'; }
# A file inside a volume, with the owner of the volume.
volume_file() { # <user> <volume> <put|show>
  # shellcheck disable=SC2016
  as "$1" podman unshare sh -c 'M=$(podman volume inspect "$1" --format "{{.Mountpoint}}")
    if [ "$3" = put ]; then echo "$2" >"$M/$2.txt"; chown --reference="$M" "$M/$2.txt"
    else cat "$M/$2.txt"; [ "$(stat -c %u:%g "$M")" = "$(stat -c %u:%g "$M/$2.txt")" ] || echo "WRONG OWNER"; fi' sh "$2" "$MARK" "$3"
}

step_seed() {
  sudo mkdir -p "$SHARE/backup-$HOST"; sudo chown 1024:100 "$SHARE/backup-$HOST"
  echo "$SHARE 127.0.0.1(rw,all_squash,anonuid=1024,anongid=100,no_subtree_check)" | sudo tee /etc/exports.d/restore-test.exports >/dev/null
  sudo systemctl start nfs-server; sudo exportfs -ra
  ( umask 077; python3 - "$STORED" "$W/config.yml" "$SHARE" <<'PY'
import sys, yaml
c = yaml.safe_load(open(sys.argv[1]))
if "backup" not in c["platform_services"]:
    c["platform_services"].append("backup")
c.update(backup_restic_password="restore-test", backup_nas_hostname="nas", backup_nas_ip="127.0.0.1", backup_nas_volume=sys.argv[3])
yaml.safe_dump(c, open(sys.argv[2], "w"), sort_keys=False)
PY
  )
  ansible-playbook playbooks/backup-only-deploy.yml >"$W/backup-deploy.log"

  occ user:setting admin restoretest marker "$MARK"
  volume_file nextcloud nextcloud-data put
  echo "$MARK" | as nextcloud podman exec -i -u www-data nextcloud-server sh -c 'mkdir -p data/admin/files && cat > data/admin/files/'"$MARK.txt"
  occ files:scan admin >/dev/null
  echo "from documents.models import Tag; Tag.objects.get_or_create(name='$MARK')" | paperless
  volume_file paperless paperless-media put
  python3 -c 'import struct,sys,zlib
def c(t,d): return struct.pack(">I",len(d))+t+d+struct.pack(">I",zlib.crc32(t+d))
open(sys.argv[1],"wb").write(b"\x89PNG\r\n\x1a\n"+c(b"IHDR",struct.pack(">IIBBBBB",64,64,8,2,0,0,0))+c(b"IDAT",zlib.compress((b"\0"+b"\x20\x80\xc0"*64)*64))+c(b"IEND",b""))' "$W/photo.png"
  web photos -o /dev/null -H "Authorization: Bearer $(immich_token)" -F "assetData=@$W/photo.png" \
    -F deviceAssetId=$MARK -F deviceId=$MARK -F fileCreatedAt=2026-01-01T00:00:00Z -F fileModifiedAt=2026-01-01T00:00:00Z \
    "https://photos.$DOMAIN/api/assets"
  volume_file syncthg systemd-syncthing-data put
  volume_file syncthg systemd-syncthing-config put
  volume_file jellyfin systemd-jellyfin-config put
  volume_file music-assistant music-assistant-data put
  volume_file "$DNS" "$DNS_VOLUME" put
  volume_file authelia authelia-data put
}

step_backup() {
  sudo rm -f /var/log/home-server-backup.log
  sudo systemctl start home-server-backup.service || { sudo tail -30 /var/log/home-server-backup.log; return 1; }
  sudo tail -2 /var/log/home-server-backup.log
  # The newest backup must win, also over an older one.
  sudo systemctl start home-server-backup.service
  sudo /usr/local/bin/home-server-backup restic snapshots --compact
}

# Nextcloud gets another ID range, as can happen on new hardware. Its images
# belong to the old range and have to go.
new_id_range() {
  as nextcloud podman system reset -f >/dev/null 2>&1
  sudo python3 - <<'PY'
for path in ("/etc/subuid", "/etc/subgid"):
    fields = [line.strip().split(":") for line in open(path)]
    start = max(int(f[1]) + int(f[2]) for f in fields)
    for f in fields:
        if f[0] == "nextcloud":
            print(f"{path}: nextcloud {f[1]} -> {start}")
            f[1] = str(start)
    open(path, "w").write("".join(":".join(f) + "\n" for f in fields))
PY
}

step_wipe() {
  local u
  for u in nextcloud paperless immich jellyfin syncthg music-assistant "$DNS" authelia; do
    as "$u" systemctl --user stop '*.service' 2>/dev/null || true
    as "$u" podman pod rm -fa >/dev/null; as "$u" podman rm -fa >/dev/null
    as "$u" podman volume prune -af >/dev/null
    [[ -z "$(as "$u" podman volume ls -q)" ]] || { echo "volumes of $u are still there" >&2; return 1; }
    # The volumes are created by units that ran already.
    [[ "$u" != nextcloud ]] || new_id_range
    as "$u" systemctl --user daemon-reload; as "$u" systemctl --user reset-failed
  done
}

step_deploy() { ansible-playbook playbooks/site.yml --skip-tags verify >"$W/deploy.log" || { grep -A5 '^fatal' "$W/deploy.log"; return 1; }; }

# RESTORE_ARGS: e.g. "-e restore_from=old" to test the format from before restic.
# shellcheck disable=SC2086
step_restore() { ansible-playbook playbooks/restore.yml ${RESTORE_ARGS:-} >"$W/restore.log" || { grep -A8 '^fatal' "$W/restore.log" | cut -c1-1500; return 1; }; tail -2 "$W/restore.log"; }

step_check() {
  local rc=0
  check() { # <what> <expected> <actual>
    if [[ "$3" == "$2" ]]; then log "ok: $1"; else log "FAILED: $1: expected '$2', got '$3'"; rc=1; fi
  }
  check "nextcloud database" "$MARK" "$(occ user:setting admin restoretest marker 2>&1)"
  check "nextcloud file index" 1 "$(as nextcloud podman exec nextcloud-postgres psql -U ncuser -d nextcloud -Atc "select count(*) from oc_filecache where path='files/$MARK.txt'" 2>&1)"
  check "nextcloud writes its data" yes "$(as nextcloud podman exec -u www-data nextcloud-server sh -c "cat data/admin/files/$MARK.txt >/dev/null && touch data/admin/files/w && rm data/admin/files/w && echo yes" 2>&1)"
  check "paperless database" True "$(echo "from documents.models import Tag; print(Tag.objects.filter(name='$MARK').exists())" | paperless 2>&1 | tail -1)"
  check "immich photo" 1 "$(immich_assets 2>&1)"
  local x
  for x in nextcloud:nextcloud-data paperless:paperless-media syncthg:systemd-syncthing-data syncthg:systemd-syncthing-config \
           jellyfin:systemd-jellyfin-config music-assistant:music-assistant-data "$DNS:$DNS_VOLUME" authelia:authelia-data; do
    check "file and owner in ${x#*:}" "$MARK" "$(volume_file "${x%%:*}" "${x#*:}" show 2>&1)"
  done
  # Single sign-on needs Authelia's and the apps' databases to match.
  if ansible-playbook playbooks/site.yml --tags verify >"$W/verify.log"; then log "ok: verify tasks"; else grep -A5 '^fatal' "$W/verify.log" | cut -c1-1500; rc=1; fi
  return $rc
}

started=0
for s in seed backup wipe deploy restore check; do
  [[ "$s" == "${KEEP_GOING_FROM:-seed}" ]] && started=1
  [[ $started -eq 1 ]] || continue
  log "$s"; "step_$s" || { log "RESULT: FAIL ($s)"; exit 1; }
done
log "RESULT: PASS"
