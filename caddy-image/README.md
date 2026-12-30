# caddy-image — custom Caddy build with DNS plugins

This directory holds the Dockerfile and CI workflow that produces
**`ghcr.io/luckynrslevin/caddy-acme`**, the Caddy image the
`caddy` role pulls. It's the same upstream `caddy:2` plus
a curated set of DNS-01 ACME provider plugins compiled in via `xcaddy`:

| Plugin | Module | When you need it |
|---|---|---|
| `caddy-dns/desec` | `dns.providers.desec` | Free `*.dedyn.io` subdomain at deSEC. deSEC has suspended new `dedyn.io` registrations until further notice — existing users only. |
| `caddy-dns/cloudflare` | `dns.providers.cloudflare` | Bring-your-own domain hosted at Cloudflare DNS. |
| `caddy-dns/hetzner` | `dns.providers.hetzner` | Bring-your-own domain hosted at Hetzner DNS. |
| `caddy-dns/dode` | `dns.providers.dode` | Bring-your-own domain at do.de (Domain Offensive). The API only manages `_acme-challenge` TXT records; A records are set manually. |
| `caddy-dns/inwx` | `dns.providers.inwx` | Bring-your-own domain hosted at INWX. |
| `caddy-dns/netcup` | `dns.providers.netcup` | Bring-your-own domain hosted at netcup. |
| `caddy-dns/porkbun` | `dns.providers.porkbun` | Bring-your-own domain hosted at Porkbun. |
| `caddy-dns/ionos` | `dns.providers.ionos` | Bring-your-own domain hosted at IONOS. |
| `caddy-dns/duckdns` | `dns.providers.duckdns` | Free `*.duckdns.org` subdomain. Only one TXT record at a time — best with a single wildcard cert. |

Bundling a module does not by itself make it usable from the
`caddy` role: the role and `homeserver.sh` still only accept
`desec` / `cloudflare` / `hetzner` until the provider-neutral
configuration from #303 lands.

## How it builds

[`.github/workflows/caddy-build.yml`](../.github/workflows/caddy-build.yml)
triggers on:

- pushes to `main` that touch `caddy-image/**` or the workflow file,
- a weekly cron (Monday 04:00 UTC) so we pick up upstream Caddy
  point releases,
- manual `workflow_dispatch` — on `main` it publishes like a push, on
  any other branch it publishes test tags only (see below),
- pull requests touching those paths (build only, nothing pushed).

It builds for `linux/amd64` + `linux/arm64`. Builds from `main` are
pushed to GHCR with three tags:

- `2` — the most recent build of that major version of Caddy, taken from the
  `FROM caddy:2` line. The caddy role uses it, so hosts stay on their major
  version when the Dockerfile moves to the next one.
- `latest` — the same build; releases up to v2.7.2 use it.
- `<run-number>` — immutable build identifier for rollback.

### Testing a branch build before merging

1. Push the branch, then in GitHub: **Actions → Build custom Caddy
   image → Run workflow** and pick the branch (or from a shell:
   `gh workflow run caddy-build.yml --ref <branch>`). The workflow file
   of the chosen branch is used.
2. The run publishes `ghcr.io/luckynrslevin/caddy-acme:test-<branch>`
   (branch name lower-cased, other characters replaced by `-`) plus
   `:test-<branch>-<run-number>`. `:2` and `:latest` are not touched, so
   production hosts with `AutoUpdate=registry` are unaffected.
3. On the test host, set in its inventory (e.g. `10-caddy.yml`):

   ```yaml
   caddy_image: "ghcr.io/luckynrslevin/caddy-acme:test-<branch>"
   ```

   and deploy with `ansible-playbook playbooks/caddy.yml --limit <host>`.
4. Remove the override again after the branch is merged.

## Adding a new DNS provider

1. Add another `--with github.com/caddy-dns/<provider>` line to
   the Dockerfile and the provider name to `DNS_PROVIDERS` in the
   check stage (the build fails if a listed module is missing).
2. Commit + push to a branch + open PR. The workflow's
   `paths` trigger means CI builds + tests the image on the PR.
3. After merge to `main`, the production tags update.

## Verifying locally

```bash
docker build -t caddy-acme-local ./caddy-image
docker run --rm caddy-acme-local caddy list-modules | grep dns.providers
```

Expected output lists one `dns.providers.<name>` line per plugin in
the table above. The Dockerfile runs the same check at build time.
