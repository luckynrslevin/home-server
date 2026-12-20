# Handover: one config file per host (issue #319)

State: 2026-12-18 (package 5 committed, end-to-end test pending). Written so that someone (or a new session) can continue without the earlier conversation.
No real host names, addresses or secrets belong in this file.

## Goal

Replace the private overlay repository (inventory, `host_vars`, Ansible Vault) with **one plain config file per host**.
The file is created on a workstation, copied to the server by the unattended installer, and stays there at
`~/.config/homeserver/config.yml` (mode 600). The copy in the operator's password manager is the master.
When this is done, the overlay repo and the vault are no longer needed.

## Decisions taken

- `homeserver.sh apply` runs **on the server**. The config file is copied there and kept (plain-text secrets, mode 600).
- `add`, `config`, `secret` and the interactive install questionnaire are **removed**. `remove` stays (teardown), and it also edits the stored config.
- Users and Caddy routes are **derived from the roles' `meta/install.yml`** (package 1). `*_override` variables adjust single entries (e.g. old UIDs).
- Config values are data, not templates: strings are passed to Ansible as unsafe text, so `{{ ... }}` in the file is not rendered.
- A release without `inventory/config.py` cannot be applied from a config file; `apply` checks this **before** checking it out.
- No converter from the old overlay (built, then dropped, PR #324 closed). The existing production host's values are carried over **by hand** at the next major upgrade.
- The production host stays on the old setup until the next major release is done. It is never touched from here.
- Work is split into packages, one PR each, each with an end-to-end test on a disposable VM.

## Status of the packages (checklist in #319)

| # | Package | State |
|---|---------|-------|
| 1 | Derive Linux users and Caddy routes from roles | merged (#320) |
| 2 | Inventory script, `apply`, unattended install on it | merged (#321) |
| 3 | `upgrade`, `remove`, `restore`, certificate restore on config hosts | merged (#322) |
| 4 | Converter | dropped, values are moved by hand |
| 5 | Remove overlay and vault code | **committed** on `feature/319-remove-overlay`; PR open, waiting for the owner to merge |
| 6 | Documentation and a complete example config | open |

### Package 5: what was done

- `homeserver.sh` rewritten as a config-only tool (about 630 lines instead of 3000): verbs `apply`, `remove`, `upgrade`, `backup`, `restore`, `uninstall` and service helpers; `install`, `add`, `config`, `secret` print what replaced them. Flags: `-r` (apply only), `-y` (uninstall asks first otherwise), `--help`. `remove` uses the UID of the existing user, so `my_linux_users_override` UIDs work.
- Deleted: `scripts/inventory_merge.py`, `build_add_update.py`, `build_remove_update.py`, `test_e2e.sh`, `test_inventory_merge.sh`, `scripts/test_e2e/`, `tests/fixtures/`, `inventory/examples/homeserver.example/`, `inventory/hosts.yml.example`.
- `ansible.cfg.example` now names `inventory/config.py`, no vault. `.gitignore` keeps overlay leftovers ignored.
- `caddy restore-certs` defaults to the `homeservers` group instead of the host name `homeserver`.
- `clean-host.sh` keeps `~/.config/homeserver/config.yml` and says so.
- `CLAUDE.md` describes the config file instead of the overlay. Code comments and the restore warning no longer name removed verbs.
- Left for package 6: the `playbooks:` and `vault:` keys in `meta/install.yml` are no longer read by anything (only `add` used them); `roles/META-SCHEMA.md` and the prose docs still describe the old flow.

## Open points

- **Package 6 (docs):** README, Setup-Guide, Quickstart, `CLAUDE.md`, diagrams, a complete example config file. Include the hints for moving the production host by hand:
  - old UIDs differ from the role defaults (e.g. the proxy user), so carry them over with `my_linux_users_override` / `caddy_reverse_proxy_services_override`;
  - `install_hostname` is the old `os_base_hostname`;
  - drop Ente keys, `backup_nas_snapshot_*`, `backup_verify_snapshot_*`, `ansible_*`, `deploy_services`;
  - write out templated values such as `paperless_url`;
  - `home_server_release` must be a release that contains `inventory/config.py`;
  - a `dashboard-config.yaml` in the old `host_vars` directory is also loaded by Ansible.
- **#323:** full `homeserver.sh restore` stops at the Nextcloud post-restore hook (`nextcloud_listen_port` is only in the role defaults). Exists on `main`, not caused by #319.
- **#315:** Syncthing web UI has no password on a fresh install.
- **#66:** automate the first-run admin setup of Music Assistant (15-minute setup window). Deferred by the owner.
- **#306 and the other open issues:** Caddy DNS-01 follow-ups, #204–#207. #206 has a broken reference ("#NEW_HASS").
- Not covered by the end-to-end test: Pi-hole and the backup flow in the standard run (backup/restore were tested by hand on a fake NFS share).
- Before the production upgrade: Synology snapshot schedule, inventory symlink, Ente to Immich migration, manual `git pull`, Paperless consume subfolders now tag documents by default (#317).
- The old private overlay repo can only be deleted after production has been moved. It contains a Tailscale auth key that should be revoked, and DNS profile files.

## Next steps

1. Owner reviews and merges the package 5 PR. Last end-to-end run (2026-12-18, this branch): apply and verify finished with `failed=0`; the saved logs do not show the result of the external HTTPS check (step 6).
2. Tick package 5 in #319.
3. #325 (Authelia), in three PRs: (a) role, `auth.<domain>` vhost and Caddy `sso: true`, (b) `oidc_clients` with Paperless and Nextcloud, (c) Immich OIDC and docs. Its secrets go into the config file like all others; `sso_users` get a plain initial password there, hashed at deploy.
4. Package 6 (docs) is still open. Fix #323 before (b).
5. Later: move the production host by hand, after the next major release.

## Important files

| Path | Purpose |
|------|---------|
| `homeserver.sh` | CLI on the server (`apply`, `remove`, `upgrade`, `backup`, `restore`, `uninstall`, service helpers) |
| `inventory/config.py` | Dynamic inventory: reads `$HOMESERVER_CONFIG` or `~/.config/homeserver/config.yml`; host = `install_hostname`; every non-`install_*` key becomes a host variable |
| `inventory/group_vars/all.yml` | Derives `deploy_services`, `my_linux_users`, `caddy_reverse_proxy_services` |
| `playbooks/lookup_plugins/service_defaults.py` | Lookup that reads users and routes from the roles' `meta/install.yml` |
| `scripts/check_config.py` | Checks that the required keys of the selected services are present (names only) |
| `scripts/edit_config.py` | Comment-preserving edits of the stored config (`set`, `has-service`, `remove-service`) |
| `scripts/alma10-iso/` | Unattended install: `homeserver-config.sh` (create the file), `build-iso.sh`, kickstart, first-boot service; README describes the flow |
| `scripts/proxmox-test/` | End-to-end test on a disposable Proxmox VM (`run.sh`, README) |
| `roles/*/*/meta/install.yml` | Per-service metadata: secrets, config variables, users, routes, removal rules |
| `scripts/test_service_defaults.py` | Unit test of the lookup |

## Commands

```bash
# Create a config file on a workstation (asks questions, generates secrets)
scripts/alma10-iso/homeserver-config.sh <host>.yml

# On the server
homeserver.sh apply <host>.yml          # install or update from the file
homeserver.sh apply -r <tag|branch>     # use another release, stored in the file afterwards
homeserver.sh remove <service> --purge  # tear down, edit the stored config
homeserver.sh upgrade                   # newest release of the current major, then apply
homeserver.sh backup | restore

# Checks
bash -n homeserver.sh
python3 scripts/test_service_defaults.py
scripts/check-role-boundaries.sh

# End-to-end test (needs the Proxmox test setup, see scripts/proxmox-test/README.md)
systemd-inhibit --what=sleep --why="e2e test" scripts/proxmox-test/run.sh -r <branch>
```

## Working rules

- Only touch VMs in the test pool; no SSH to the production host; secrets are neither printed nor committed.
- No real domains, addresses or secrets in the repo, examples, issues or PRs.
- Branch, PR, owner merges. Never push to `main`. Do not run `run.sh` from a checkout whose branch you switch meanwhile.
- Squash merge: `gh pr merge <n> --squash --match-head-commit <sha>`.
