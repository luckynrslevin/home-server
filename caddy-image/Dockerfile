# Custom Caddy image with bundled DNS-01 ACME provider plugins.
#
# Why this exists:
#   The official `caddy:latest` image doesn't include any DNS provider
#   plugins, so Caddy can't run the DNS-01 ACME challenge — the
#   platform's only supported cert path. Bundle a curated set of
#   providers so any of them works without a per-user rebuild:
#     - deSEC       (free *.dedyn.io subdomain; new registrations
#                    currently suspended by deSEC)
#     - Cloudflare  (BYO domain)
#     - Hetzner DNS (BYO domain)
#     - do.de / Domain Offensive (BYO domain; API only manages
#                    _acme-challenge TXT records)
#     - INWX, netcup, Porkbun, IONOS (BYO domain)
#     - Duck DNS    (free *.duckdns.org subdomain)
#
# Add more providers by extending the xcaddy line below AND the
# DNS_PROVIDERS list in the check stage; the image rebuilds
# automatically via .github/workflows/caddy-build.yml (also on PRs).

FROM caddy:builder AS builder
RUN xcaddy build \
    --with github.com/caddy-dns/desec \
    --with github.com/caddy-dns/cloudflare \
    --with github.com/caddy-dns/hetzner \
    --with github.com/caddy-dns/dode \
    --with github.com/caddy-dns/inwx \
    --with github.com/caddy-dns/netcup \
    --with github.com/caddy-dns/porkbun \
    --with github.com/caddy-dns/ionos \
    --with github.com/caddy-dns/duckdns

FROM caddy:latest
COPY --from=builder /usr/bin/caddy /usr/bin/caddy

# Fail the build if a provider module is missing from the binary
# (e.g. a typo in the xcaddy line). Runs on every CI build, PRs included.
ARG DNS_PROVIDERS="desec cloudflare hetzner dode inwx netcup porkbun ionos duckdns"
RUN caddy list-modules > /tmp/modules && \
    for p in $DNS_PROVIDERS; do \
        grep -qx "dns.providers.$p" /tmp/modules \
            || { echo "missing module dns.providers.$p" >&2; exit 1; }; \
    done && \
    rm /tmp/modules
