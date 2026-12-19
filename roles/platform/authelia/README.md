# authelia

Single sign-on for the web UIs: Caddy asks Authelia (`forward_auth`) before it
passes a request on. Portal: `https://auth.<caddy_domain>`.

## Enable

Add `authelia` to `platform_services` (re-run
`scripts/alma10-iso/homeserver-config.sh`, which creates the secrets and the
first account) and apply the file.

```yaml
sso_users:
  - { name: alice, password: "...", email: alice@example.com }
```

Accounts and passwords are changed in the config file only; apply it again.

## What is protected

The dashboard and every Caddy route with `sso: true` (Pi-hole, Syncthing,
Music Assistant). `sso_bypass` lists path regexes left open (health checks).
Routes are changed with `caddy_reverse_proxy_services_override`, e.g.
`{ subdomain: music, sso: false }`; the dashboard with
`caddy_dashboard_sso: false`.

Only browser access goes through this. Do not protect sites that mobile apps,
WebDAV or API clients use.

## Second factor

Set `authelia_policy: two_factor`. Registering TOTP or a passkey asks for a
one-time code; there is no mail on the host, read it with:

```bash
sudo su - authelia -c 'podman exec authelia cat /data/notification.txt'
```

Sessions are kept in memory, so applying the config signs everyone out.
