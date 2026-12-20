# Single sign-on

With `authelia` in `platform_services`, the web UIs share one login. There is
nothing to click through: the setup script and `homeserver.sh apply` do all of
it.

## Accounts

The config file holds two accounts in `sso_users`, created by
`scripts/alma10-iso/homeserver-config.sh`:

| Account | Group | Meant for |
|---|---|---|
| `admin` | `admins` | Setting up and running the server |
| `user` | `users` | Everyday use |

Passwords are changed in the config file only; apply it again.

## Per app

| App | How it signs in | `admin` | `user` |
|---|---|---|---|
| Dashboard | Authelia gate | yes | yes |
| Pi-hole, Syncthing | Authelia gate (`admins` only), then the app's own login | yes | no |
| Paperless | OIDC through Authelia | administrator | normal account |
| Nextcloud | OIDC through Authelia | administrator (group `admin`) | normal account |
| Music Assistant | Authelia gate, then its own login | yes | yes |
| Jellyfin, Immich | own login (part 3 of #325) | | |

Paperless and Nextcloud create the accounts of `sso_users` on every deploy
and link them to the Authelia login of the same name. An existing account
with that name, such as Paperless's `admin`, is linked rather than
duplicated. Nobody else can create an account through the sign-in.

## When Authelia is down

Each app keeps a local admin login, with its password in the config file:

| App | Local login | Password |
|---|---|---|
| Paperless | `https://paperless.<domain>/accounts/login/?process=login`, user `admin` | `paperless_admin_password` |
| Nextcloud | `https://cloud.<domain>/login?direct=1`, user `ncadmin` | `nextcloud_admin_password` |

## How apps join

An app declares its OIDC client in `meta/install.yml`:

```yaml
side_effects:
  oidc_clients:
    - client_id: paperless
      client_name: Paperless
      subdomain: paperless
      redirect_paths: ["/accounts/oidc/authelia/login/callback/"]
      token_endpoint_auth_method: client_secret_basic
      secret_var: paperless_oidc_client_secret
```

`secret_var` names a generated secret of the app (`inventory_vars`). Authelia
registers the client with a hash of that secret; the app gets the secret
itself. Inside a rootless pod the server's LAN address points back at the
pod, so the pod resolves `auth.<domain>` to the host gateway
(`--add-host=auth.<domain>:host-gateway`).

Nextcloud was the identity provider for Paperless before; its `oidc` app is
switched off when Authelia is deployed.
