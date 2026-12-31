# `roles/*/<svc>/meta/install.yml` — schema reference

What a service brings with it. No per-service code lives anywhere else:

- `scripts/alma10-iso/homeserver-config.sh` asks for the settings and
  generates the secrets in `inventory_vars`; `scripts/check_config.py` checks
  that they are there.
- `inventory/group_vars/all.yml` derives Linux users, Caddy routes and OIDC
  clients from `side_effects`.
- `homeserver.sh remove` follows `on_remove`.

## Top-level fields

| Field | Required | Description |
|---|---|---|
| `display_name` | yes | Name shown by the setup script. |
| `description` | yes | One-line summary. |
| `dashboard` | no | The card on the dashboard: `text` (a few words) and `icon` (the `d` of an SVG path, 32x32, drawn as lines). Without it: a house. |
| `rootful` | no | `true` for rootful containers (currently only shairportsync). Default `false`. |
| `inventory_vars` | yes | Keys the role needs in the config file. Can be empty `[]`. |
| `side_effects` | yes | Users, routes and clients the role brings with it. |
| `on_remove` | yes | What `homeserver.sh remove` cleans up. |

`playbooks` and `vault` in existing files are left over from the old setup;
nothing reads them.

## `inventory_vars[]`

| `type` | Extra fields | Value |
|---|---|---|
| `secret` | `generator` (shell command) | kept if present, else generated |
| `secret_prompt` | `prompt`, `confirm` | typed by the user, hidden |
| `config` | `prompt`, `default` (literal or `host_detect:<key>`) | asked, with the default |
| `literal` | `value` | always the given value |
| `computed` | `template` | not in the config file; the role's defaults compute it |

`host_detect` keys: `lan_subnet`, `lan_gateway`.

`user_facing: true` marks a password a person logs in with. The restore warns
that it may differ from the restored data.

## `side_effects`

- `caddy_reverse_proxy_services`: list of routes (`subdomain`, `port`,
  optional `proto`, `sso`, `sso_bypass`, `admin_only`).
- `my_linux_users`: dict of user → `{uid, gid}`.
- `oidc_clients`: list of sign-in clients the app registers at Authelia
  (`client_id`, `client_name`, `subdomain`, `redirect_paths`, `secret_var`;
  optional `redirect_uris`, `token_endpoint_auth_method`, and `sign_out`
  (`method`, `path`): the app's address that ends its session, called when
  someone signs out anywhere). See
  `docs/SSO-Bootstrap.md`.

The config file can change single entries with
`caddy_reverse_proxy_services_override` and `my_linux_users_override`. Routes to
other devices come from `external_services` (see the dashboard role).

## `on_remove`

| Field | Description |
|---|---|
| `inventory_vars_to_clear` | Keys deleted from the stored config on every remove. |
| `inventory_vars_to_clear_on_purge` | Keys deleted only with `--purge`, because kept volumes still depend on them (database passwords). |
| `volumes_to_preserve_unless_purge` | Podman volumes that survive `remove` without `--purge`. |

## Adding a new role

See [docs/PLATFORM-CONTRACT.md](../docs/PLATFORM-CONTRACT.md#adding-a-new-role).
