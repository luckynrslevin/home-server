# caddy

Front-door web server and reverse proxy. **Mandatory** in this
project: every per-service web UI is fronted at
`https://<subdomain>.<caddy_domain>` with real Let's Encrypt
certificates issued via the DNS-01 ACME challenge, and direct
per-service HTTP ports are not exposed in the firewall.
`caddy_domain`, `caddy_acme_provider` and the provider credentials
(`caddy_acme_token` or `caddy_acme_credentials`) must be set in
the config file; the role asserts this at the top of the play.

## Container image

`ghcr.io/luckynrslevin/caddy-acme:latest` — Caddy + bundled DNS-01
plugins (see the provider table below) compiled in via xcaddy.
See [`../../caddy-image/`](../../../caddy-image/) for the Dockerfile +
GitHub Actions workflow that publishes this tag, and for how to test
a branch build (`caddy_image: …:test-<branch>`).

## Service user

`webproxy` (UID/GID 1011) — rootless.

## Variables

| Variable                        | Default | Purpose |
|---------------------------------|---------|---------|
| `caddy_image`                   | `ghcr.io/luckynrslevin/caddy-acme:latest` | Caddy build with the bundled DNS-01 plugins. |
| `caddy_listen_port`             | `9080`  | Internal HTTP port. Firewall forwards `80 → caddy_listen_port`. |
| `caddy_listen_port_https`       | `9443`  | Internal HTTPS port. Firewall forwards `443 → caddy_listen_port_https`. |
| `caddy_domain`                  | `""`    | **Required.** Server domain (e.g. `myhome.dedyn.io`, `home.example.com`). |
| `caddy_reverse_proxy_services`  | `[]`    | List of `{subdomain, port, proto?}` dicts — one per proxied service. |
| `caddy_acme_provider`           | `""`    | **Required.** DNS provider for the ACME DNS-01 challenge — a key of `caddy_acme_providers` (table below). |
| `caddy_acme_token`              | `""`    | API token for single-credential providers. |
| `caddy_acme_credentials`        | `{}`    | Several credentials (or a non-default key name), keys as in the module docs. Wins over `caddy_acme_token`. |
| `caddy_acme_subdomain`          | `""`    | For `desec`: the dedyn.io subdomain (without `.dedyn.io`). Used by `homeserver.sh`. |
| `caddy_acme_zone`               | `""`    | Informational only (BYO apex zone). |
| `caddy_acme_ca`                 | `""`    | ACME directory; set to the LE staging URL on test hosts. |
| `caddy_acme_ca_roots`           | `""`    | Root certificates (PEM) of that CA, for Technitium's sign-in through Authelia. Filled in by the setup script. |
| `caddy_acme_propagation_delay`  | `2m`, deSEC `5m` | Wait before the CA validates the TXT record. |
| `caddy_acme_propagation_timeout`| `""`    | `-1` disables Caddy's own nameserver check. Empty: disabled only if the host can't reach outside DNS on port 53. |
| `caddy_acme_resolvers`          | `[]`    | Optional resolvers for Caddy's propagation check. |
| `caddy_run_verification`        | `true`  | TLS smoke test for every site name at the end of the role (tag `verify`). |

## TLS issuer

Caddy issues real Let's Encrypt certificates via the **DNS-01
challenge** against your DNS provider. No port-forwarding from the
public internet, no per-device CA install, no browser warnings —
every client trusts LE roots out of the box.

Supported providers (all bundled in the image; `caddy_acme_providers`
in `defaults/main.yml` is the source of truth):

| `caddy_acme_provider` | Credentials | Notes |
|---|---|---|
| `desec` | `caddy_acme_token` (key `token`) | Free `*.dedyn.io`. deSEC has suspended new registrations — existing users only. |
| `dode` | `caddy_acme_token` (key `api_token`) | do.de / Domain Offensive "Let's Encrypt API-Token". API manages only `_acme-challenge` TXT. |
| `cloudflare` | `caddy_acme_token` (key `api_token`) | Zone-scoped API token with DNS edit permission. |
| `hetzner` | `caddy_acme_token` (key `api_token`) | Hetzner DNS API token. |
| `duckdns` | `caddy_acme_token` (key `api_token`) | Free `*.duckdns.org`; one TXT at a time. |
| `ionos`, `inwx`, `netcup`, `porkbun` | `caddy_acme_credentials` | Several values — keys as in the respective `caddy-dns/<name>` module docs. |

Setup per provider (token, A records): [docs/Setup-Guide/01-DNS-provider.md](../../../docs/Setup-Guide/01-DNS-provider.md).

**Credentials never land in files.** Each value becomes a Podman
secret `caddy_acme_<key>` of the `webproxy` user, the quadlet maps it
to `CADDY_ACME_<KEY>`, and the Caddyfile reads `{$CADDY_ACME_<KEY>}`.
Caddy is restarted automatically when a value changes.

**Records.** Caddy only manages the `_acme-challenge` TXT records.
`<caddy_domain>` and `*.<caddy_domain>` must point to the server's LAN
IP at the provider (set once by hand; `homeserver.sh` shows them,
writes them for deSEC, and checks them via DNS-over-HTTPS).

Caddy issues **one cert per site name** — the apex (`<caddy_domain>`)
plus one cert for every entry in `caddy_reverse_proxy_services`. Each
cert's DNS-01 challenge writes to its own `_acme-challenge.<name>`
TXT, so concurrent challenges never collide on the same RRset.

(Earlier versions used a single wildcard cert with one shared site
block, but the apex + wildcard ACME orders ran in parallel and both
DNS-01 challenges wrote to the SAME `_acme-challenge.<domain>` TXT
name — under deSEC's RRset-replace semantics, one would clobber the
other and Caddy would fall back to staging certs. See issue #170.)

For N reverse-proxied services + apex, you get N+1 ACME orders on
first deploy. Way under Let's Encrypt's 50-certs-per-domain-per-week
rate limit for a typical home-server (~12 services). Renewals happen
on each cert's own schedule so there's no surge.

### Example: deSEC (default platform path)

```yaml
caddy_domain: "myhome.dedyn.io"
caddy_acme_provider: "desec"
caddy_acme_subdomain: "myhome"
caddy_acme_token: "..."
```

### Example: BYO domain at do.de, test host behind a DNS firewall

```yaml
caddy_domain: "test.example.de"
caddy_acme_provider: "dode"
caddy_acme_token: "..."
caddy_acme_ca: "https://acme-staging-v02.api.letsencrypt.org/directory"
caddy_acme_propagation_timeout: "-1"
```

### Example: provider with several credentials (netcup)

```yaml
caddy_domain: "home.example.com"
caddy_acme_provider: "netcup"
caddy_acme_credentials:
  customer_number: "12345"
  api_key: "..."
  api_password: "..."
```

### Reverse proxy configuration example

The routes come from the selected roles (`side_effects` in their
`meta/install.yml`). The config file can change or add single ones:

```yaml
caddy_reverse_proxy_services_override:
  - { subdomain: music, sso: false }              # change an entry
  - { subdomain: printer, port: 8631 }            # add one on this host
```

Web pages of other devices (router, NAS) go into `external_services`, see
[dashboard](../dashboard/README.md#links-to-other-devices).

### DNS records

LAN clients need to resolve `*.<caddy_domain>` to the homeserver's
LAN IP. Public A records at the provider do this everywhere; in
addition the pihole role's wildcard local-DNS fragment answers
`<caddy_domain>` and `*.<caddy_domain>` locally — see
[roles/pihole/README.md](../pihole/README.md#wildcard-local-dns-for-the-caddy-acme-domain).

For roaming Tailscale clients, see
[docs/Tailscale-DNS-Setup.md](../../../docs/Tailscale-DNS-Setup.md).

## Secrets

| Variable | Purpose |
|---|---|
| `caddy_acme_token` | API token for single-credential providers. |
| `caddy_acme_credentials` | Several provider credentials. |

Both are kept in the host's config file.

## Firewall ports

- **80/tcp** (port-forward → `caddy_listen_port`) — Let's Encrypt's HTTP-01 challenge isn't used (we use DNS-01); port 80 is just for the standard `http://*` → `https://*` redirect Caddy serves automatically.
- **443/tcp** (port-forward → `caddy_listen_port_https`)

## Endpoints

- Dashboard: `https://<caddy_domain>/`
- Per-service: `https://<subdomain>.<caddy_domain>/` (one per
  `caddy_reverse_proxy_services` entry)

## Volumes

- `caddy-data` — TLS certificates issued by Let's Encrypt and
  auto-renewed, plus the ACME account key. **Backed up** so a
  rebuilt host can restore the certs instead of re-issuing N+1
  fresh ones (and burning slots in LE's per-domain weekly rate
  limit during testing cycles).
- `caddy-config` — runtime config. Regenerated.
- `caddy-etc` — staged `Caddyfile` (rendered from Jinja2 template).

## Deployment

```bash
ansible-playbook playbooks/caddy.yml --limit homeserver
```

The role:
1. Asserts the provider is supported and its credentials are set.
2. Stores the credentials as Podman secrets (`caddy_acme_<key>`).
3. Creates `/var/www/dashboard` with SELinux label `container_file_t`.
4. Stages the templated `Caddyfile` into `caddy-etc`.
5. Opens firewall ports 80 + 443.
6. Restarts Caddy if a credential changed, otherwise runs
   `caddy reload` so config changes apply without a restart.
7. Verifies (tag `verify`) that every site name serves a certificate
   on this host, waiting up to 20 min for all of them together
   (`caddy_verify_timeout`). It names the sites still without one.

On first deploy Caddy contacts Let's Encrypt once per site name
(apex + each reverse-proxied subdomain), writes a temporary TXT
record at `_acme-challenge.<name>` per challenge, waits for DNS
propagation (`caddy_acme_propagation_delay`, 2 min, with deSEC 5, to give
recursive resolvers time to clear any negative cache), then issues
the cert. HTTPS for every site is live
within a few minutes after the play finishes; subdomains may go
live one-by-one as their orders complete.

### Behind a DNS firewall

If only the DNS service may query outside servers, Caddy's own check of the
TXT record fails and certificates silently stop renewing. The role tests this
at every deploy and switches the check off when no outside server answers. A
firewall that redirects DNS queries instead of dropping them is not detected:
set `caddy_acme_propagation_timeout: "-1"` there.

Expiry date of a certificate:

```bash
curl -sv https://photos.home.example.com/ 2>&1 | grep 'expire date'
```

## Cross-role dependencies

Pairs with [dashboard](../dashboard/README.md). Caddy is the public
face; dashboard is the content. Either can be deployed first.

When reverse proxy is enabled, pairs with
[pihole](../pihole/README.md) for the LAN-side wildcard DNS record
(so `*.<caddy_domain>` resolves to the homeserver's LAN IP without
going to public DNS).

## Operational helpers

Run via `homeserver.sh caddy <action>` (the dispatcher lists all
helpers if you omit the action):

- `restore-certs [HOST] [-- IMPL_ARGS]` — splice the LE-issued cert
  tree out of the most recent `caddy-data` tarball on NAS and into
  the freshly-deployed `caddy-data` volume. Useful after a
  `clean-host.sh` + reinstall cycle: it lets you skip a fresh ACME
  issuance (and dodges LE's 5-certs-per-week rate limit) by reusing
  the certs that were valid before the wipe.

  Only `/data/caddy/certificates/` is restored — the Caddyfile and
  the rest of the volume's runtime state are left as the new install
  rendered them, so no risk of reverting config drift.

  Impl flags (after `--`):
  - `--from PATH` — restore from a specific tarball instead of the
    newest one. Mostly useful when the newest tar was taken under
    staging CA and you want the prior prod tar.
  - `--dry-run` — print which tarball would be used and which certs
    it contains (CN, issuer, expiry) without touching the volume.

  Reports the restored cert's subject + issuer + expiry on completion
  so you can confirm you got a real cert and not a staging one.
