#!/usr/bin/env bash
# Upgrade test: publish made-up releases to this host only, and check that it
# installs, refuses and offers them as docs/Releases.md says. Includes a failing
# backup, a failing release, a power cut in the middle and the dashboard's button.
#
# Runs ON THE TEST VM, after run.sh and with data in the apps, because every
# upgrade makes a backup:
#   scripts/proxmox-test/upgrade-test.sh --install-test-releases
#
# The checkout gets a local repository as origin; nothing reaches GitHub. At the
# end, also after a failure, origin and the config file are put back; run
# `homeserver.sh apply` then. KEEP_GOING_FROM=<step> resumes at a step.
set -euo pipefail

[[ "${1:-}" == --install-test-releases ]] || { sed -n '2,14p' "$0"; exit 2; }
export PATH="$HOME/.local/bin:$PATH"
REPO="$HOME/home-server" STORED="$HOME/.config/homeserver/config.yml"
W="$HOME/upgrade-test" STATE=/var/lib/home-server-releases/state.json
plain() { python3 "$REPO/scripts/config_file.py" cat "$STORED"; }
cfg() { plain | python3 -c 'import sys,yaml; print(yaml.safe_load(sys.stdin).get(sys.argv[1], ""))' "$1"; }
[[ "$(cfg install_hostname)" == *test* ]] || { echo "install_hostname does not contain 'test'. Refusing." >&2; exit 1; }
DOMAIN=$(cfg caddy_domain)
insecure=(); [[ "$(cfg caddy_acme_ca)" != *staging* ]] || insecure=(--insecure)
log() { echo "==> $(date +%T) $*"; }
die() { echo "FAIL: $*" >&2; exit 1; }
state() { python3 -c 'import json,sys; s=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$STATE" "$1"; }
expect() { # expect <wanted> <what> <actual>
  [[ "$3" == "$1" ]] || die "$2: expected '$1', got '$3'"; log "ok: $2: $3"; }
marker() { cat /etc/home-server-upgrade-test 2>/dev/null || echo none; }
# The number of snapshots does not grow: only the last one of a day is kept.
newest() { sudo /usr/local/bin/home-server-backup find authelia | python3 -c 'import json,sys; s=json.load(sys.stdin)["authelia"]; print(s[sys.argv[1]])' "$1"; }
night() { sudo systemctl start home-server-upgrade.service; }

publish() { # publish <tag> <marker> [<task that fails>]: commit, tag and release
  ! git -C "$W/work" rev-parse -q --verify "refs/tags/$1" >/dev/null || return 0   # resumed
  ( cd "$W/work"
    python3 - "$2" "${3:-}" <<'PY'
import sys
task = f"""
- name: Upgrade test
  hosts: homeservers
  become: true
  gather_facts: false
  tasks:
    - name: Leave the marker of this release
      ansible.builtin.copy: {{content: "{sys.argv[1]}\\n", dest: /etc/home-server-upgrade-test, mode: "0644"}}
"""
if sys.argv[2]:
    task += "    - name: Fail on purpose\n      ansible.builtin.fail: {msg: broken release}\n"
base = open("playbooks/site.yml").read().split("\n# UPGRADE TEST")[0]
open("playbooks/site.yml", "w").write(base + "\n# UPGRADE TEST" + task)
PY
    git -c user.name=test -c user.email=test@example.com commit -qam "$1"
    git tag "$1"; git push -q origin "$1" )
  python3 - "$W/releases.json" "$1" <<'PY'
import json, os, sys
path, tag = sys.argv[1:]
old = json.load(open(path)) if os.path.exists(path) else []
json.dump([{"tag_name": tag, "html_url": f"https://example.com/{tag}", "draft": False, "prerelease": False}, *old], open(path, "w"))
PY
}

PICK_USER='import json, sys, yaml
users = yaml.safe_load(sys.stdin)["sso_users"]
user = next(u for u in users if ("admins" in (u.get("groups") or [])) == (sys.argv[1] == "admins"))
print(json.dumps({"username": user["name"], "password": user["password"]}))'
web_login() { # web_login <group>: cookie jar of the first account with (admins) or without it
  plain | python3 -c "$PICK_USER" "$1" | curl -sS --fail "${insecure[@]}" -o /dev/null -c "$W/$1.jar" -H 'Content-Type: application/json' -d @- "https://auth.$DOMAIN/api/firstfactor"
}
web() { # web <group> <path> [curl arguments]
  local jar="$W/$1.jar" path="$2"; shift 2
  curl -sS --max-time 20 "${insecure[@]}" -b "$jar" -H 'Accept: application/json, text/html' "$@" "https://$DOMAIN$path"; }
order() { # order <group> <tag>: HTTP code of the button's request
  web "$1" /api/upgrade -o /dev/null -w '%{http_code}' -H "Origin: https://$DOMAIN" \
    -H 'Content-Type: application/json' -d "{\"release\": \"$2\"}"; }

put_back() {
  local rc=$?
  set +e
  [[ ! -e /usr/local/bin/home-server-backup.off ]] || sudo mv /usr/local/bin/home-server-backup.off /usr/local/bin/home-server-backup
  if [[ -e "$W/config.before" ]]; then
    git -C "$REPO" remote set-url origin "$(cat "$W/origin.before")"
    install -m 600 "$W/config.before" "$STORED"
    # A later run makes them again, from another commit.
    git -C "$REPO" tag --list 'v9[01].*' | xargs -r git -C "$REPO" tag -d >/dev/null
  fi
  rm -f "$W"/*.jar
  [[ $rc -eq 0 ]] && log "RESULT: PASS" || log "RESULT: FAIL (exit $rc)"
}
trap put_back EXIT

step_setup() {
  ! grep -q "^# UPGRADE TEST" "$REPO/playbooks/site.yml" || die "a test release is installed: run homeserver.sh apply first"
  mkdir -p "$W"; chmod 700 "$W"
  [[ ! -e "$W/config.before" ]] || die "$W is left from another run: look at it, then delete it"
  install -m 600 "$STORED" "$W/config.before"
  git -C "$REPO" remote get-url origin >"$W/origin.before"
  git clone -q --bare "$REPO" "$W/origin.git"
  git -c advice.detachedHead=false clone -q "$W/origin.git" "$W/work"
  publish v90.0.0 v90.0.0
}
step_start() {
  bash "$REPO/homeserver.sh" apply -r v90.0.0 >"$W/start.log" 2>&1 || { tail -40 "$W/start.log"; die "apply v90.0.0"; }
  expect v90.0.0 "installed release" "$(marker)"
  expect "None None" "offers" "$(state 's["minor"], s["major"]' | tr -d '(),')"
}
step_minor() {
  local before; before=$(newest time)
  publish v90.0.1 v90.0.1
  night
  expect v90.0.1 "minor release installed at night" "$(marker)"
  expect v90.0.1 "config file" "$(cfg home_server_release)"
  expect done "state" "$(state 's["run"]["state"]')"
  [[ "$(newest time)" > "$before" ]] || die "no backup was made"
  expect v90.0.0 "release noted in that backup" "$(newest release)"
  night
  expect v90.0.1 "nothing to do the next night" "$(marker)"
}
step_backup_fails() {
  publish v90.0.2 v90.0.2 broken
  sudo mv /usr/local/bin/home-server-backup /usr/local/bin/home-server-backup.off
  ! night || die "the upgrade went on without a backup"
  sudo mv /usr/local/bin/home-server-backup.off /usr/local/bin/home-server-backup
  expect v90.0.1 "nothing installed without a backup" "$(marker)"
  expect "[]" "to be tried again" "$(state 's["failed"]')"
}
step_release_fails() {
  ! night || die "a broken release was reported as installed"
  expect v90.0.1 "config file after a broken release" "$(cfg home_server_release)"
  expect "failed ['v90.0.2']" "state" "$(state 's["run"]["state"] + " " + str(s["failed"])')"
  local before; before=$(state 's["run"]["started"]')
  night
  expect "$before" "not tried again" "$(state 's["run"]["started"]')"
  web_login admins; sudo systemctl start home-server-dashboard.service
  web admins / >"$W/admins.html"
  grep -q "upgrade to v90.0.2 failed" "$W/admins.html" || die "admins do not see the failure"
  publish v90.0.3 v90.0.3
  night
  expect v90.0.3 "the next release repairs it" "$(marker)"
}
step_major() {
  local before; before=$(state 's["run"]["started"]')
  publish v91.0.0 v91.0.0
  night
  expect "v90.0.3 $before" "a major release is not installed at night" "$(marker) $(state 's["run"]["started"]')"
  sudo systemctl start home-server-dashboard.service
  web_login admins; web_login users
  web users / >"$W/users.html"; web admins / >"$W/admins.html"
  grep -q "v91.0.0" "$W/users.html" && ! grep -q 'id="upgrade"' "$W/users.html" || die "page of a user"
  grep -q 'data-release="v91.0.0"' "$W/admins.html" || die "no button for admins"
  expect 403 "a user presses the button" "$(order users v91.0.0)"
  expect 409 "a release that is not on offer" "$(order admins v90.0.0)"
  expect 202 "an admin presses the button" "$(order admins v91.0.0)"
  expect 409 "pressed twice" "$(order admins v91.0.0)"
  # The page asks like this. Caddy and Authelia restart meanwhile.
  local answer="" last="" try
  for try in $(seq 720); do
    answer=$(web admins /api/upgrade 2>/dev/null | python3 -c 'import json,sys; s=json.load(sys.stdin); print(s["state"], s.get("step", ""))' 2>/dev/null) || answer=""
    [[ -z "$answer" || "$answer" == "$last" ]] || { log "page shows: $answer"; last="$answer"; }
    [[ "$answer" == running* ]] || [[ "$(state 's["run"]["state"]')" == running ]] || [[ -e /run/home-server-accounts/upgrade.json ]] || break
    sleep 5
  done
  expect v91.0.0 "major release installed" "$(marker)"
  expect "done v91.0.0" "state" "$(state 's["run"]["state"] + " " + s["run"]["release"]')"
  web_login admins
  expect done "the page after signing in again" "$(web admins /api/upgrade | python3 -c 'import json,sys; print(json.load(sys.stdin)["state"])')"
  web admins / >"$W/admins.html"
  ! grep -q 'id="upgrade"' "$W/admins.html" || die "the button is still there"
  expect "$(sudo python3 -c 'import json; print(len(json.load(open("/etc/home-server-backup.json"))["apps"]))')" "backups marked to be kept" \
    "$(sudo /usr/local/bin/home-server-backup restic snapshots --json --tag before-v91.0.0 | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))')"
}
step_cut_off() {
  publish v91.0.1 v91.0.1
  sudo systemctl start --no-block home-server-upgrade.service
  local try
  for try in $(seq 360); do [[ "$(state 's["run"].get("step", "")')" != install ]] || break; sleep 5; done
  sleep 60
  # A second change of the host has to wait for the first.
  timeout 5 bash "$REPO/homeserver.sh" apply >"$W/lock.log" 2>&1 || true
  grep -q "waiting for it" "$W/lock.log" || die "two changes at the same time"
  sudo systemctl kill --signal=KILL home-server-upgrade.service
  for try in $(seq 30); do systemctl is-active -q home-server-upgrade.service || systemctl show -p ActiveState home-server-upgrade.service | grep -q activating || break; sleep 1; done
  # As after a power cut, when nothing could be reported: the check that runs
  # after every start does it.
  sudo systemctl start home-server-release-check.service
  expect "failed ['v91.0.1']" "state after the cut" "$(state 's["run"]["state"] + " " + str(s["failed"])')"
  bash "$REPO/homeserver.sh" apply -r v91.0.1 >"$W/repair.log" 2>&1 || { tail -40 "$W/repair.log"; die "repair by hand"; }
  expect "v91.0.1 []" "repaired by hand" "$(marker) $(state 's["failed"]')"
}
step_way_back() {
  sudo systemctl start home-server-backup.service   # one made by v91
  find_release() { sudo /usr/local/bin/home-server-backup find "$@" authelia | python3 -c 'import json,sys; print(json.load(sys.stdin)["authelia"]["release"])'; }
  expect v91.0.1 "newest backup" "$(find_release)"
  expect v90.0.3 "backup for the release before" "$(find_release --release v90.0.3)"
  bash "$REPO/homeserver.sh" apply -r v90.0.3 >"$W/back.log" 2>&1 || { tail -40 "$W/back.log"; die "apply v90.0.3"; }
  expect "v90.0.3 v91.0.1" "back, and the new major release is offered again" "$(marker) $(state 's["major"]["tag"]')"
}

go="${KEEP_GOING_FROM:-setup}" on=0
for step in setup start minor backup_fails release_fails major cut_off way_back; do
  [[ "$step" == "$go" ]] && on=1
  [[ $on -eq 1 ]] || continue
  if [[ "$step" != setup ]]; then   # after setup, and again when resuming
    git -C "$REPO" remote set-url origin "$W/origin.git"
    ( cd "$REPO"; python3 scripts/edit_config.py "$STORED" set home_server_releases_url "file://$W/releases.json"
      [[ ! -e "$W/release" ]] || python3 scripts/edit_config.py "$STORED" set home_server_release "$(cat "$W/release")" )
  fi
  log "--- $step"
  "step_$step"
  [[ "$step" == setup ]] || cfg home_server_release >"$W/release"
done
