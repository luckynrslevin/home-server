# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

Ansible automation for a single-host home server (AlmaLinux 10; Fedora and AlmaLinux 9 are not tested regularly). Every workload runs in podman containers via systemd quadlets. There is no orchestrator — all "deployment" is `ansible-playbook` against one host. The guiding principle is **rebuild over repair**: roles are written so a from-scratch reinstall + restore-from-backup is the supported recovery path, not in-place fixes.

## One config file per host

Real host configuration and secrets never live in this repo. Each host is described by **one YAML config file, encrypted with ansible-vault** (`scripts/config_file.py`; password in `<file>.key`, plain files are accepted), created on a workstation with `scripts/alma10-iso/homeserver-config.sh` and kept on the server at `~/.config/homeserver/config.yml` (mode 600). The master copy lives in the operator's password manager.

- `inventory/config.py` is the dynamic inventory: it reads `$HOMESERVER_CONFIG`, else `~/.config/homeserver/config.yml`. The host name is `install_hostname`; every non-`install_*` key becomes a host variable (as unsafe text, so `{{ ... }}` in the file is not rendered).
- `inventory/group_vars/all.yml` derives `deploy_services`, `my_linux_users` and `caddy_reverse_proxy_services` from the selected roles' `meta/install.yml`; `*_override` variables adjust single entries.
- `scripts/check_config.py` checks the required keys; `scripts/edit_config.py` edits the stored file without losing comments.

The old private overlay repo, `host_vars` and Ansible Vault are gone. A checkout that still has `inventory/host_vars` is refused by `homeserver.sh apply`. **Never put real hostnames, IPs, or secrets into the repo, examples, or GitHub issues/PRs.**

## Common commands

```bash
# On the server: install or update from the config file (stored afterwards)
homeserver.sh apply [<file>] [-r <release>]
homeserver.sh remove <service> [--purge]
homeserver.sh upgrade [--major]           # docs/Releases.md; minor ones also at night
homeserver.sh backup | restore | uninstall
homeserver.sh caddy restore-certs        # per-service helper

# Plain Ansible against the config inventory (one host)
ansible-playbook playbooks/site.yml
ansible-playbook playbooks/technitium.yml --skip-tags verify

# Install role dependencies (currently just luckynrslevin.podman_quadlet)
ansible-galaxy install -r roles/requirements.yml -p .ansible/roles/

# Checks
bash -n homeserver.sh
python3 scripts/test_service_defaults.py
python3 scripts/test_accounts.py
python3 scripts/test_check_images.py
python3 scripts/test_releases.py
scripts/check-role-boundaries.sh
ansible-lint
```

No secrets in commits: `scripts/install-gitleaks.sh`, then once per clone `git config core.hooksPath .githooks`. The workflow *Secrets* scans the whole history on every push; a false alarm goes into `.gitleaksignore` by its fingerprint.

`ansible.cfg` is gitignored — homeserver.sh writes it on every run from `ansible.cfg.example`; dev workstations bootstrap it once via `cp ansible.cfg.example ansible.cfg` and point `HOMESERVER_CONFIG` at a config file.

End-to-end test on a disposable Proxmox VM: `scripts/proxmox-test/run.sh` (see its README).

SSH to hosts by alias only (`ssh homeserver`, `ssh ans-test`) — never with raw IPs + key flags.

## Architecture

### Platform vs apps

`roles/` is split into two layers:

- `roles/platform/` — infrastructure every app may rely on: `caddy`, `authelia`, `technitium` (successor of `pihole`, which stays until all hosts have moved), `backup`, `os-base`, `os-audio`, `dashboard`.
- `roles/apps/` — self-contained application roles. Apps depend on platform contracts only; **never** on each other.

The only allowed app→platform couplings are documented in `docs/PLATFORM-CONTRACT.md` (caddy proxy, LAN DNS, backup manifests, `my_linux_users`, `smtp_*`, `luckynrslevin.podman_quadlet`). The boundary is enforced by `scripts/check-role-boundaries.sh`.

`ansible.cfg`'s `roles_path` resolves roles by name across both layers, so playbooks reference `- role: <name>` without caring where the role lives.

A new role is an **app by default**. Promote to platform only when ≥2 apps depend on it.

### site.yml is the contract

`playbooks/site.yml` is the only playbook that should grow when a new service is added. Each host's `deploy_services` list is derived from `platform_services` + `apps` in its config file, and every optional role in `site.yml` is gated by `"<name>" in (deploy_services | default([]))`. **Caddy is mandatory and asserted** in pre_tasks — every web UI in the project is reverse-proxied through it on `https://*.<caddy_domain>` with real Let's Encrypt certificates (DNS-01 against the provider in `caddy_acme_provider`). Per-service HTTP ports are not exposed on the LAN. `caddy_domain` is also asserted.

Single-service playbooks (`playbooks/technitium.yml` etc.) exist for fast iteration but `site.yml` is the source of truth.

### Roles follow one shape

Each app role under `roles/apps/<name>/` (and each platform role under `roles/platform/<name>/`) looks like:

- `defaults/main.yml` — all tunables, including a `backup_manifest` (see below)
- `tasks/main.yml` — create rootless user + group, enable linger, enable `podman-auto-update.timer`, deploy quadlet templates, hand off to `luckynrslevin.podman_quadlet`
- `tasks/postinstall.yml` — first-boot configuration (API tokens, DB seeding, etc.)
- `tasks/verify.yml` — end-to-end smoke test that hard-fails the play on regression; gated by `<role>_run_verification` and tagged `verify`
- `tasks/restore.yml` — role-specific restore steps invoked by `playbooks/restore.yml`
- `templates/quadlets/*.container.j2`, `*.pod.j2`, `*.network.j2` — systemd quadlet units
- `templates/volumes/...` and `files/volumes/...` — content bind-mounted into containers

### Rootless-by-default container model

Each app gets its own dedicated Linux user (UID/GID pinned via `my_linux_users.<name>` in inventory). Quadlets are deployed under that user's `~/.config/containers/systemd/` and managed by `systemctl --user`. Linger is enabled so units survive logout. Image updates ride `podman-auto-update.timer`; quadlets that should auto-update declare `AutoUpdate=registry`. Rootful is used only when rootless is infeasible (e.g. shairport-sync needing host audio/network).

### luckynrslevin.podman_quadlet handles the heavy lifting

The Galaxy role at `roles/requirements.yml` (currently v1.2.4) does the actual quadlet rendering, image pre-pull (before stopping the old container, so DNS etc. stay up during upgrade), `--policy=newer` selection, and the Docker Hub rate-limit fallback (warn + reuse cached image). **Don't hand-roll image pulls or `systemctl --user daemon-reload` in app roles** — call into the Galaxy role.

### Backup is generic; roles declare a manifest

`roles/platform/backup/` is a single role that walks every other role's `backup_manifest` (a cross-role shared variable name, intentionally not prefixed — see `.ansible-lint`), and makes one restic snapshot per app: its volumes, `pg_dump`s of its databases, its image versions and the release of this project. The `method` of a volume (tar, rsync) only matters for restoring backups from before restic.

Restore is `playbooks/restore.yml` plus `playbooks/tasks/restore_generic.yml` plus each role's `tasks/restore.yml`. When adding a backed-up service, add its `backup_manifest` in `defaults/main.yml` rather than touching the backup role.

### Verification is part of deploy

Most app roles ship a `tasks/verify.yml` that asserts the service actually works post-deploy (e.g. Technitium verifies that settings match the config file, the block lists are loaded, a canary is blocked and no other resolver is used). These run by default and hard-fail the play. Skip with `--skip-tags verify` or `<role>_run_verification: false`.

## Conventions worth knowing

- Role names with hyphens (`paperless-ngx`) match upstream project names; `role-name` is in `.ansible-lint` `skip_list` for that reason. The `deploy_services` tokens and playbook filenames use the same hyphenated names — don't rename.
- `var_naming_pattern` is loosened to `^[a-z_][a-z0-9_]*$` so `backup_manifest` (and other intentionally-shared cross-role vars) lint cleanly.
- Image tags name the major version (`:12`) and the quadlet sets `AutoUpdate=registry`: fixes arrive on their own, a new major version is a reviewed change. Where a project has no such tag, use the closest one it publishes that still gets fixes (`:3.6`; `:latest` for shairport-sync, which keeps no data). Databases also name the OS release (`postgres:16-trixie`). A daily workflow (`scripts/check_images.py`) reports newer versions in an issue labelled `container-updates`; containers that belong to an app are compared with that app's own compose file.
- Releases reach the hosts on their own: minor ones at night, major ones through a button on the dashboard (`scripts/releases.py`, `docs/Releases.md`). Anything that converts data or has no simple way back is a major release.
- Container images default to GHCR mirrors where available to dodge anonymous Docker Hub rate limits.
- LAN IPs that other roles depend on (the home server itself, the NAS) must be set as DHCP reservations on the router. See `docs/Quickstart.md`, step 2.
- Dev workflow: GitHub issue → branch → implement → document → PR → user review → merge. Don't push to `main` directly.
