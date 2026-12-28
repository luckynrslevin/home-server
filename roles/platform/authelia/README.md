# authelia

Single sign-on for the web UIs: Caddy asks Authelia (`forward_auth`) before it
passes a request on. Portal: `https://auth.<caddy_domain>`.

## Enable

Add `authelia` to `platform_services` (re-run
`scripts/alma10-iso/homeserver-config.sh`, which creates the secrets and asks
for `admin` and any further accounts, generating passwords left empty) and apply the file.

```yaml
sso_users:
  - { name: admin, password: "...", email: admin@example.com, groups: [admins] }
  - { name: anna, password: "...", email: anna@example.com, groups: [users] }
```

At least one account must be in the group `admins`, and each needs its own
e-mail address.

Accounts and passwords are changed in the config file; apply it again. Admins
can also [add a user on the dashboard](../../../docs/SSO-Bootstrap.md#add-a-user-on-the-dashboard).

## What is protected

The dashboard and every Caddy route with `sso: true` (Pi-hole, Syncthing,
Music Assistant). Pi-hole and Syncthing have `admin_only: true`: only the group
`admins` gets in. Every app keeps its own login as well, because containers and
local users on the server reach the app ports without passing Caddy. Their
passwords are in the config file (`pihole_admin_password`,
`syncthing_admin_password`). `sso_bypass` lists path regexes left open (health checks).
Routes are changed with `caddy_reverse_proxy_services_override`, e.g.
`{ subdomain: music, sso: false }`; the dashboard with
`caddy_dashboard_sso: false`.

Caddy removes Authelia's session cookie from requests before it passes them to
an app. The cookie is valid for all sites, so an app that sees it could act as
the signed-in person elsewhere.

Only browser access goes through this. Do not protect sites that mobile apps,
WebDAV or API clients use.

## Second factor

Set `authelia_policy: two_factor`. Registering TOTP or a passkey asks for a
one-time code; there is no mail on the host, read it with:

```bash
sudo su - authelia -c 'podman exec authelia cat /data/notification.txt'
```

Sessions are kept in memory, so applying the config signs everyone out.

## OpenID Connect

Apps that declare `oidc_clients` in their `meta/install.yml` (Paperless,
Nextcloud, Immich) sign in through Authelia, see
[docs/SSO-Bootstrap.md](../../../docs/SSO-Bootstrap.md). The provider needs
`authelia_oidc_hmac_secret` and `authelia_oidc_jwk` (an RSA key) from the
config file; client secrets are stored as hashes. Without such an app the
provider stays off, because Authelia does not start it without a client.
