# Step 1: DNS provider — domain, A records, API token

Every web UI of the home server lives at `https://<service>.<domain>`
with a real Let's Encrypt certificate. Caddy obtains the certificates
via the **DNS-01 challenge**: it creates a temporary TXT record
`_acme-challenge.<name>` through your DNS provider's API, Let's Encrypt
checks it from the internet, done. No port forwarding, no per-device
CA install.

You do three things once, at your provider. `homeserver.sh` asks for
the result and checks it.

## 1. Pick a provider and a domain

Supported (bundled in the Caddy image):

| Provider | `caddy_acme_provider` | Credentials |
|---|---|---|
| do.de / Domain Offensive | `dode` | one token |
| Cloudflare | `cloudflare` | one token |
| Hetzner DNS | `hetzner` | one token |
| Duck DNS (free `*.duckdns.org`) | `duckdns` | one token |
| deSEC (free `*.dedyn.io`) — **existing users only**, new registrations suspended | `desec` | one token, see [01-deSEC-account.md](01-deSEC-account.md) |
| IONOS, INWX, netcup, Porkbun | `ionos`, `inwx`, `netcup`, `porkbun` | several values → `caddy_acme_credentials` (below) |

The **DNS zone must be hosted at that provider** (its nameservers),
not only the domain registration.

Choose the server's domain. It can be the zone itself (`example.com`)
or a name below it (`home.example.com`, `test.example.com` for a test
host). All services become `<service>.<domain>`.

## 2. Create two A records

Both point to the server's **LAN IP** (a DHCP reservation on your
router, see README "Network prerequisites"):

| Name (relative to the zone) | Type | Value |
|---|---|---|
| `home` (the domain itself) | A | `192.168.x.y` |
| `*.home` | A | `192.168.x.y` |

(For `home.example.com` in zone `example.com`. If the domain *is* the
zone, the first name is `@`/empty and the second is `*`.)

Don't add AAAA records for these names unless the server has a
stable IPv6 address you want to use.

A private IP in public DNS is fine — it is only reachable from your
LAN / VPN. Many routers block such answers ("DNS rebind protection"),
also when they only forward to the DNS server of this project. Add your domain as an
exception there:

- Fritz!Box: Heimnetz → Netzwerk → Netzwerkeinstellungen → DNS-Rebind-Schutz → Hostnamen-Ausnahmen
- OpenWrt: Network → DHCP and DNS → Filter → Domain whitelist, or
  `uci add_list dhcp.@dnsmasq[0].rebind_domain='example.com' && uci commit dhcp && /etc/init.d/dnsmasq restart`

Symptom: `dig +short <name> @<server-ip>` returns the LAN IP, but
`dig +short <name>` (via the router) returns nothing.

**deSEC:** skip this step — `homeserver.sh` writes both records via
the deSEC API.

## 3. Create the API token

| Provider | Where |
|---|---|
| do.de | Domains → Einstellungen → "Let's Encrypt API-Token" (click the refresh icon to generate). Can only manage `_acme-challenge` TXT records — exactly what's needed. Regenerating invalidates the old token. |
| Cloudflare | My Profile → API Tokens → "Edit zone DNS" template, limited to your zone. |
| Hetzner DNS | DNS Console → API tokens. |
| Duck DNS | Token shown on the duckdns.org start page after login. |
| deSEC | Token Management (see [01-deSEC-account.md](01-deSEC-account.md)). |

Keep the token in your password manager. It goes into the config file in
Step 5.

### Providers with several credentials

`homeserver-config.sh` only asks for a single token. For the providers that
need several values, write them into the config file yourself, with keys
exactly as documented by the module (`github.com/caddy-dns/<provider>`), e.g.
netcup:

```yaml
caddy_acme_provider: netcup
caddy_acme_credentials:
  customer_number: "12345"
  api_key: "..."
  api_password: "..."
```

## 4. Check before installing (optional)

DNS-over-HTTPS works even where outbound DNS (port 53) is blocked:

```bash
curl -s 'https://dns.google/resolve?name=home.example.com&type=A'
curl -s 'https://dns.google/resolve?name=anything.home.example.com&type=A'
```

Both must return your server's LAN IP. `homeserver.sh apply` runs the same
check and waits up to five minutes for the records.

## Test hosts

- Answer "y" to the **Let's Encrypt staging** question of
  `homeserver-config.sh` (sets `caddy_acme_ca`): no rate limits, but
  browsers warn. To switch back, remove `caddy_acme_ca` from the config file
  and apply it.
- If the network only lets the DNS service query outside DNS servers, answer "y" to
  the propagation check question (sets `caddy_acme_propagation_timeout: "-1"`;
  Caddy then skips its own nameserver check, Let's Encrypt validates from
  outside anyway). Without that answer, every deploy checks whether outside DNS
  is blocked and skips it if so.

➡️ **[Step 2: SMTP account](02-smtp-account.md)**
