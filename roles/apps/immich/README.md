# immich

[Immich](https://immich.app/) — self-hosted photo and video backup with
iOS/Android auto-upload, timeline, albums and sharing. Deployed as a
rootless Podman pod (server + Postgres/VectorChord + Valkey, optional
machine-learning). Successor to Ente Photos, see
[#299](https://github.com/luckynrslevin/home-server/issues/299).

## Container images

| Container | Image |
|-----------|-------|
| immich-server | `ghcr.io/immich-app/immich-server:<immich_version>` |
| immich-postgres | `ghcr.io/immich-app/postgres:19-vectorchord1.5.0` |
| immich-valkey | `docker.io/valkey/valkey:9@sha256:…` |
| immich-machine-learning | `ghcr.io/immich-app/immich-machine-learning:<immich_version>` — only when `immich_ml_enabled: true` |

### Updates

Server and machine-learning follow the minor releases of the major version in
`immich_version` (`AutoUpdate=registry`). Postgres and Valkey are pinned,
because Immich supports only certain extension versions. A daily check on
GitHub (`scripts/check_images.py`) compares them with the newest release of our
major version and reports a difference in an issue. To move to a new
major version:

1. Read its release notes and migration guide.
2. Set `immich_version` and copy the `database` / `redis` image references
   from that release's `docker-compose.yml`
   (`https://github.com/immich-app/immich/releases/download/<version>/docker-compose.yml`)
   into `immich_postgres_image` / `immich_valkey_image`.
3. Test it as a major release of this project (`docs/Releases.md`): with a
   large library, and back.

#### From v3 to v4

Nothing to do by hand. `tasks/upgrade_postgres.yml` converts the database from
PostgreSQL 14 to 19 once, with Immich's `-upgrade` image. That needs free space
for a second copy of the database. Then Immich rebuilds its search indexes.

The old database stays in the folder `14.bak` of the volume. Nothing uses it
any more; to free the space:

```bash
sudo -iu immich podman exec immich-postgres rm -r /var/lib/postgresql/data/14.bak
```

The mobile app must be version 3 or 4. To go back, see `docs/Releases.md`. A
backup made with v3 is restored with the release that made it, and then
upgraded.

## Service user

`immich` (UID/GID 1016) — rootless.

## Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `immich_version` | `v4` | Server + ML image tag: major version, or an exact one such as `v4.0.1`. |
| `immich_listen_port` | `2283` | Host port Caddy reverse-proxies. Not opened in the firewall. |
| `immich_subdomain` | `photos` | `https://<sub>.<caddy_domain>`. Keep in step with `caddy_reverse_proxy_services`. |
| `immich_ml_enabled` | `false` | Deploy the ML container and enable smart search / face recognition / OCR. Needs several GB RAM + CPU. |
| `immich_admin_email` | `admin@<caddy_domain>` | Admin login (Immich logs in by e-mail). |
| `immich_admin_password` | (generated) | Bootstrap admin password. |
| `immich_db_password` | (generated) | Postgres password, `[A-Za-z0-9]` only. |
| `immich_oidc_client_secret` | (generated) | Client secret for the sign-in through Authelia. |
| `immich_sso_redirect_login` | `true` | With `authelia`: the login page goes straight to the portal. |
| `immich_time_zone` | `Europe/Berlin` | Container TZ. |
| `immich_external_libraries` | `[]` | Read-only host dirs for Immich external libraries: `[{src: /host/path, dest: /mnt/external/x}]`. The `immich` user must be able to read them (SELinux label / permissions). |
| `immich_config_overrides` | `{}` | Deep-merged into the server config (see below). |
| `immich_run_verification` | `true` | Run `tasks/verify.yml` after deploy. |

## Server configuration (`immich.json`)

The role renders `~immich/immich/immich.json` from
`immich_config_base` + `immich_config_overrides` and passes it via
`IMMICH_CONFIG_FILE`. Settings in that file are **read-only in the admin
UI** — change them in the config file and apply it. Defaults tuned
for a single-CPU host:

- `machineLearning.enabled` follows `immich_ml_enabled`
- software transcoding only (`transcode: required`, `preset: ultrafast`, 720p)
- low job concurrency: one video at a time, thumbnails by the number of CPU
  cores (`immich_thumbnail_concurrency`: cores - 1, from 1 to 4)
- Immich's own DB dumps off (the backup role does `pg_dump`)
- new-version check off (versions are pinned in this role)

Example override in the config file:

```yaml
immich_config_overrides:
  ffmpeg:
    targetResolution: "1080"
```

Reference: <https://docs.immich.app/install/config-file>

## First start

`tasks/postinstall.yml` waits for `/api/server/ping` (first boot runs all
migrations — several minutes on small hardware) and creates the admin
account via `POST /api/auth/admin-sign-up`. No web wizard. Log in with
`immich_admin_email` and `immich_admin_password` from the config file.

Mobile app: server URL `https://photos.<caddy_domain>`.

## Single sign-on

With `authelia` deployed, the login page sends you to Authelia; the mobile app
offers the same sign-in. `tasks/sso.yml` creates an account for everyone in
`sso_users`, group `admins` as administrator. Immich links the Authelia login
to the account with the same e-mail address at the first sign-in. With the
default addresses, `admin` is the same account as the local admin. Nobody else
can sign up. Signing out signs you out of all apps. Local login:
`/auth/login?autoLaunch=0`. See
[docs/SSO-Bootstrap.md](../../../docs/SSO-Bootstrap.md).

The link stays when an e-mail address changes, so change it in Immich as well
as in the config file, or the next deploy creates a second account.

If Authelia's database is lost (`remove authelia --purge`), its logins get new
identifiers and Immich refuses them. Clear the old links once:

```bash
sudo su - immich -c "podman exec immich-postgres psql -U immich -d immich -c 'UPDATE \"user\" SET \"oauthId\" = NULL'"
```

## Volumes and backup

| Volume | Mount | Backup |
|---|---|---|
| `immich-data` | `/data` (library, upload, profile, backups) | yes |
| `immich-postgres-data` | `/var/lib/postgresql/data` | as a dump |
| `immich-thumbs` | `/data/thumbs` | none — regenerated |
| `immich-encoded-video` | `/data/encoded-video` | none — regenerated |
| `immich-cache` | `/cache` | none — filled by Immich |
| `immich-valkey-data` | `/data` of Valkey (waiting jobs) | none |
| `immich-ml-cache` | `/cache` (ML only) | none — models re-downloaded |

### Restore

`playbooks/restore.yml --tags immich` restores `immich-data`, then
`tasks/restore.yml` stops `immich-server`, drops/recreates the DB, loads
the dump (with Immich's documented `search_path` fix), empties the job
queue, re-creates the
`.immich` mount markers in the empty thumbs/encoded-video volumes (Immich
refuses to boot without them), starts the server and queues the
"missing" thumbnail and transcode jobs. On a single CPU those can take
hours; the library is usable meanwhile.

## Verification

`tasks/verify.yml` (tag `verify`) fails the play when:

- `immich-server`, `immich-postgres`, `immich-valkey` (and ML, if
  enabled) aren't running, or an ML container exists while ML is off
- `/api/server/ping` through Caddy doesn't answer `pong`
- the running version differs from `immich_version`
- the admin login with the inventory password fails
- with `authelia`: an account in `sso_users` can't sign in through it, or
  ends up in the wrong Immich account or role, or signing out doesn't lead to
  Authelia
- the live config doesn't reflect `immich.json` (ML flag, external domain)

## Disabling ML after it was enabled

Setting `immich_ml_enabled: false` stops deploying the ML quadlet but
doesn't remove an existing one. Remove it once:

```bash
sudo -u immich XDG_RUNTIME_DIR=/run/user/1016 systemctl --user stop immich-machine-learning
sudo rm ~immich/.config/containers/systemd/immich-machine-learning.container
sudo -u immich XDG_RUNTIME_DIR=/run/user/1016 systemctl --user daemon-reload
```

Verification flags a leftover ML container.

## Migrating from Ente Photos

The `entephoto` and `entephoto-export` roles were removed (#299). A host
that still runs them must migrate **before** it is upgraded, because the
new release can neither export from Ente nor remove it:

1. Run a fresh `entephoto-export` (originals + Takeout-style JSON
   sidecars on the NAS).
2. Deploy Immich and import with
   [`immich-go`](https://github.com/simulot/immich-go)
   (`upload from-google-photos` understands the sidecars) using an API key
   created in the Immich UI.
3. Switch the mobile apps to Immich and verify.
4. `homeserver.sh remove entephoto-export`, then
   `homeserver.sh remove entephoto`.
5. Upgrade, and change the Immich entry in `caddy_reverse_proxy_services`
   from `immich` to `photos`.
