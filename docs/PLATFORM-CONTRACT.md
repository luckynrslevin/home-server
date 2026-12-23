# Platform Contract

This document defines the **only** ways an application role may depend on the rest of the project. Anything outside this contract is an app-internal concern.

## Layout

```
roles/
  platform/   # infrastructure every app may rely on
  apps/       # self-contained application roles
```

A new role is an **app by default**. Promote to platform only when ≥2 apps depend on it.

## Contract surface

Apps may rely on the following — nothing else.

### 1. Caddy reverse proxy (`roles/platform/caddy`)

Caddy fronts every web UI on `https://<svc>.<caddy_domain>` with Let's Encrypt certificates issued via DNS-01 (provider-neutral, see roles/platform/caddy/README.md). Apps emit a route snippet via the established Caddy pattern; per-service HTTP ports stay unpublished on the LAN.

Caddy is **mandatory** — `playbooks/site.yml` asserts it.

A route may set `sso: true` to require a login when `authelia` is deployed (and
`sso_bypass`, a list of path regexes left open). Browser-only UIs only.
`admin_only: true` additionally limits the site to accounts in the group
`admins`. An app keeps its own login behind single sign-on.

An app with OIDC declares `side_effects.oidc_clients` in its
`meta/install.yml` and may read `sso_enabled`, `sso_issuer` and `sso_users`
(name, password, email, groups; group `admins` means administrator). See
`docs/SSO-Bootstrap.md`.

### 2. LAN DNS (`roles/platform/technitium`, or `pihole` on hosts not moved yet)

`*.<caddy_domain>` resolves to the home-server's LAN IP. Apps assume this exists; no app reaches into the DNS server's config.

### 3. Backup manifests (`roles/platform/backup`)

Apps declare a `backup_manifest` in `defaults/main.yml`. The backup role reads manifests from any role in `platform_services + apps` (the union exposed by `inventory/group_vars/all.yml` as `deploy_services` for back-compat). **App behavior is unchanged whether or not backup is deployed** — the manifest is free metadata.

Schema: see `roles/META-SCHEMA.md`.

### 4. `my_linux_users`

Provides `{uid, gid, home, …}` per service user. Apps look up their own entry. The dict is derived from the roles' `meta/install.yml`; `my_linux_users_override` in the config file changes single entries.

### 5. `smtp_*` variables

Optional. Apps that send mail (paperless-ngx, nextcloud, backup alerts) consume the standard names (`smtp_host`, `smtp_port`, `smtp_username`, `smtp_password`, `smtp_from`) and must gracefully no-op if undefined.

### 6. `luckynrslevin.podman_quadlet` Galaxy role

Apps deploy quadlets via this role. No app should hand-roll `systemctl --user daemon-reload`, image pre-pulls, or registry fallback — call into the Galaxy role.

## Anti-contract

- An app role **MUST NOT** `include_role` / `import_role` another app's role.
- An app role **MUST NOT** read another app's defaults, files, templates, or volumes.
- A platform role **MUST NOT** depend on any app role.

These rules are enforced by `scripts/check-role-boundaries.sh`.

## Adding a new role

1. Default to `roles/apps/<name>/`.
2. Describe it in `meta/install.yml` ([schema](../roles/META-SCHEMA.md)): secrets and settings, Linux user, Caddy route, OIDC client. The setup script, the inventory and Caddy read it from there.
3. Declare a `backup_manifest` in `defaults/main.yml` if the role has state worth restoring, and add the role to `playbooks/restore.yml`.
4. Add `tasks/verify.yml`, a playbook `playbooks/<name>.yml` and an entry in `playbooks/site.yml`.
5. Add the app to `installable` in `scripts/alma10-iso/homeserver-config.sh` and its keys to `docs/config.example.yml`.
6. Run `scripts/check-role-boundaries.sh` and `python3 scripts/test_service_defaults.py` before opening a PR.
