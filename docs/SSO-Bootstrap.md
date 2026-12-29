# Single sign-on

With `authelia` in `platform_services`, the web UIs share one login. There is
nothing to click through: the setup script and `homeserver.sh apply` do all of
it.

## Accounts

The config file holds the accounts in `sso_users`. The setup script
`scripts/alma10-iso/homeserver-config.sh` asks for them: `admin` always exists,
add one more for each person.

| Group | Meant for |
|---|---|
| `admins` | Setting up and running the server (`admin`) |
| `users` | Everyday use |

Passwords are changed in the config file only; apply it again.

### Add a user on the dashboard

Admins find the form *Add a user* at the end of the dashboard. It adds a normal
account to the config file **on the server** and sets it up in Authelia,
Paperless, Nextcloud, Immich and Jellyfin. Authelia restarts for this, so
everybody signs in again.

- Copy the new entry to your own copy of the config file. Otherwise the account
  is missing the next time you apply that copy.
- Administrators are added in the config file only.
- An account that exists in Paperless or Nextcloud under the same name, or in
  Immich with the same e-mail address, is linked to the new one.
- Music Assistant has its own accounts; add one there.

If it fails: `journalctl -u home-server-accounts-worker` on the server.

How it works: a service without rights takes the request, from Caddy and for
admins only. A second one, running as the admin user, checks it, writes the
config file and runs `playbooks/accounts.yml`. There is no form without
Authelia or with `caddy_dashboard_sso: false`.

## Per app

| App | How it signs in | `admins` | `users` |
|---|---|---|---|
| Dashboard | Authelia gate | full page | page without the admin sites |
| Technitium | Authelia gate (`admins` only), then OIDC through Authelia (button *Single Sign-On*) | administrator | no |
| Syncthing | Authelia gate (`admins` only), then the app's own login | yes | no |
| Paperless | OIDC through Authelia | administrator | normal account |
| Nextcloud | OIDC through Authelia | administrator (group `admin`) | normal account |
| Music Assistant | Authelia gate, then its own login | yes | yes |
| Immich | OIDC through Authelia, web and mobile app | administrator | normal account |
| Jellyfin | own login, same name and password | administrator | normal account |

Paperless, Nextcloud and Immich create the accounts of `sso_users` on every
deploy and link them to the Authelia login: Paperless and Nextcloud by name,
Immich by e-mail address. An existing account that matches, such as
Paperless's `admin`, is linked rather than duplicated. Nobody else can create
an account through the sign-in.

Technitium creates its account at the first sign-in, named after the e-mail
address. Its local account `admin` is a separate one.

Jellyfin's TV and mobile apps cannot sign in through Authelia. The deploy
creates the accounts inside Jellyfin instead and sets their passwords to those
in the config file, so a password changed in Jellyfin is reset by the next
apply.

Removing an account from `sso_users` ends its sign-in through Authelia, but the
accounts inside the apps stay. Delete them there, Jellyfin's in particular: it
still accepts the old password.

## Signing out

Signing out of Paperless, Nextcloud or Immich, or with *Sign out* on the
dashboard, signs this browser out of all of them and of Authelia, and ends at
its sign-in page. After signing in you are on the dashboard. Other browsers and
the mobile apps stay signed in.

- The sites behind the Authelia gate (Technitium, Syncthing, Music Assistant)
  are closed at once as well. Their own logins, and Jellyfin's, are not part of
  the single sign-on and stay in the browser until you sign out there.
- The *Logout* button on Authelia's own page ends only the Authelia session.

How it works: Caddy serves `https://auth.<domain>/logout`. The page calls the
sign-out address of every app that declares one (`sign_out`, see below).

## When Authelia is down

Each app keeps a local admin login, with its password in the config file:

| App | Local login | Password |
|---|---|---|
| Paperless | `https://paperless.<domain>/accounts/login/?loggedout=1`, user `admin` | `paperless_admin_password` |
| Nextcloud | `https://cloud.<domain>/login?direct=1`, user `ncadmin` | `nextcloud_admin_password` |
| Immich | `https://photos.<domain>/auth/login?autoLaunch=0`, `admin@<domain>` | `immich_admin_password` |
| Technitium | `http://127.0.0.1:5380` on the server, e.g. through `ssh -L 5380:127.0.0.1:5380 <server>`, user `admin` | `technitium_admin_password` |
| Jellyfin | always its own login, user `jellyfinadmin` | `jellyfin_admin_password` |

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
      sign_out: { method: GET, path: "/accounts/logout/" }
```

`redirect_paths` are paths on the app's own site. Full addresses, such as the
custom scheme of a mobile app, go into the optional `redirect_uris`.

`secret_var` names a generated secret of the app (`inventory_vars`). Authelia
registers the client with a hash of that secret; the app gets the secret
itself. Inside a rootless pod the server's LAN address points back at the
pod, so the pod resolves `auth.<domain>` to the host gateway
(`--add-host=auth.<domain>:host-gateway`).

Nextcloud was the identity provider for Paperless before; its `oidc` app is
switched off when Authelia is deployed.
