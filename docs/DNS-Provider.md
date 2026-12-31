# DNS provider: domain, A records, API token

Every web UI of the home server lives at `https://<service>.<domain>` with a
real Let's Encrypt certificate. Caddy obtains the certificates through the
**DNS-01 challenge**: it creates a temporary TXT record
`_acme-challenge.<name>` through your DNS provider's API, and Let's Encrypt
checks it from the internet. No port of your router is opened, and no device
needs a certificate installed.

You do three things once, at your provider.

## 1. Pick a provider and a domain

| Provider | `caddy_acme_provider` | Credentials |
|---|---|---|
| do.de / Domain Offensive | `dode` | one token |
| Cloudflare | `cloudflare` | one token |
| Hetzner DNS | `hetzner` | one token |
| Duck DNS (free `*.duckdns.org`) | `duckdns` | one token |
| deSEC (free `*.dedyn.io`), **existing users only**: new registrations are suspended (December 2026) | `desec` | one token |
| IONOS, INWX, netcup, Porkbun | `ionos`, `inwx`, `netcup`, `porkbun` | [several values](#providers-with-several-credentials) |

The **DNS zone must be hosted at that provider** (its nameservers), not only the
domain registration.

The server's domain can be the zone itself (`example.com`) or a name below it
(`home.example.com`). All services become `<service>.<domain>`.

## 2. Create two A records

Both point to the server's address in your home network. It must not change:
set it by hand in the config file, or reserve it on your router (DHCP
reservation).

| Name (relative to the zone) | Type | Value |
|---|---|---|
| `home` (the domain itself) | A | `192.168.x.y` |
| `*.home` | A | `192.168.x.y` |

This is for `home.example.com` in the zone `example.com`. If the domain *is* the
zone, the first name is `@` or empty and the second is `*`.

- **Duck DNS** has one address per name; names below it follow.
- **deSEC:** skip this step. `homeserver.sh apply` writes both records through
  deSEC's API, with the token from step 3.
- Do not add AAAA records unless the server has a stable IPv6 address.

A private address in public DNS is fine: it can only be reached from your own
network.

### Rebind protection of the router

Many routers block names that lead to private addresses, also when they only
forward to the DNS server of this project. Add your domain as an exception:

- Fritz!Box: Heimnetz → Netzwerk → Netzwerkeinstellungen → DNS-Rebind-Schutz → Hostnamen-Ausnahmen
- OpenWrt: Network → DHCP and DNS → Filter → Domain whitelist, or
  `uci add_list dhcp.@dnsmasq[0].rebind_domain='example.com' && uci commit dhcp && /etc/init.d/dnsmasq restart`

Symptom: `dig +short <name> @<server-ip>` returns the address, but
`dig +short <name>` (through the router) returns nothing.

## 3. Create the API token

| Provider | Where |
|---|---|
| do.de | Domains → Einstellungen → "Let's Encrypt API-Token" (the refresh icon generates it). It can only manage `_acme-challenge` TXT records, exactly what is needed. A new token makes the old one invalid. |
| Cloudflare | My Profile → API Tokens → template "Edit zone DNS", limited to your zone. |
| Hetzner DNS | DNS Console → API tokens. |
| Duck DNS | On the start page of duckdns.org after signing in. |
| deSEC | Token Management → **+**, default permissions. It is shown only once. |

Keep the token in your password manager. `homeserver-config.sh` asks for it.

### Providers with several credentials

`homeserver-config.sh` only asks for a single token. For the providers that
need several values, choose any provider there, then correct the config file by
hand: remove `caddy_acme_token` and write the keys exactly as documented by the module
(`github.com/caddy-dns/<provider>`), for example netcup:

```yaml
caddy_acme_provider: netcup
caddy_acme_credentials:
  customer_number: "12345"
  api_key: "..."
  api_password: "..."
```

## 4. Check before installing (optional)

```bash
curl -s 'https://dns.google/resolve?name=home.example.com&type=A'
curl -s 'https://dns.google/resolve?name=anything.home.example.com&type=A'
```

Both must return your server's address. `homeserver.sh apply` runs the same
check and waits up to five minutes for the records.

## Test hosts

- Answer "y" to the **Let's Encrypt staging** question of
  `homeserver-config.sh` (sets `caddy_acme_ca`): no rate limits, but browsers
  warn. To switch back, run the script again, answer "n" and apply the file.
- If the network only lets the DNS service query outside DNS servers, answer
  "y" to the propagation check question (sets
  `caddy_acme_propagation_timeout: "-1"`; Caddy then skips its own nameserver
  check, Let's Encrypt validates from outside anyway). Without that answer,
  every deploy checks whether outside DNS is blocked and skips it if so.
