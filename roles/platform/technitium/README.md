# technitium

[Technitium DNS Server](https://technitium.com/dns/): ad blocking, local names
and recursive resolution in one rootless container.

Successor of `pihole` (Pi-hole + Unbound); test results are in
[#334](https://github.com/luckynrslevin/home-server/issues/334). Select one of
the two in `platform_services`, never both; the role refuses to run otherwise.

There is no move in place from a host that runs Pi-hole: install a new host and
restore the other services from the backup.

## How it is configured

Technitium reads its environment variables only on the first start. After
that, [`library/technitium_config.py`](library/technitium_config.py) compares
settings and zones with the config file through the HTTP API and changes what
differs. `tasks/verify.yml` runs the same module in check mode, so it also
reports changes made in the web console.

- **Settings** the role does not name keep the value from the web console.
  Set more of them with `technitium_settings_extra`.
- **Zones** the role makes carry the comment "Managed by Ansible
  (home-server)". They are removed when they are no longer in the config file.
  Other zones are not touched.
- **Admin password:** if the server refuses the one in the config file (changed
  there or in the web console, or an older backup restored), the role resets it
  to the value from the config file.

## Local names

`<caddy_domain>` and `*.<caddy_domain>` point to this host. The zone forwards
everything else to the server itself (`this-server`), so other record types,
such as the `_acme-challenge` TXT records, still resolve normally.

`technitium_local_dns_records` adds single names. With
`technitium_local_router` set, names below `technitium_domain_name` and the
reverse lookup of `technitium_local_network` are asked at the router. The
reverse zone covers whole octets: a `/23` becomes a `/16`.

## Variables

See [`defaults/main.yml`](defaults/main.yml). `technitium_admin_password` is
required (at least 12 characters), e.g. from `openssl rand -hex 24`.

## Ports, volumes, web console

- The container uses the network of the host (`Network=host`). The port
  forwarding of rootless Podman (pasta) lost about 1 % of the queries when 20
  arrived at once. The container can therefore reach services that listen
  only on the host itself.
- **53** tcp and udp, forwarded by the firewall to 1053, where the server listens
  (firewalld policy `dns-local` does the same for queries the host sends to
  its own LAN address)
- Web console: `https://dns.<caddy_domain>`, behind Authelia (admins only) if
  that is deployed
- `technitium-config` (backed up): settings, zones, accounts, block lists
- `technitium-logs` (not backed up)

## Sign-in

With Authelia, its accounts in the group `admins` sign in with the button
*Single Sign-On* and are administrators. The local account `admin` stays: this
role uses it for the API, and it works when Authelia is down
([how](../../../docs/SSO-Bootstrap.md#when-authelia-is-down)). DNS itself does
not need Authelia.

## Not done yet

- Query log per client in the web console (needs a Technitium app)

## Known limits

- **Custom records replace the whole name.** Technitium answers everything for
  that name and the names below it, so a record for `example.com` hides the real
  `www.example.com`. Records have an IPv4 address only.
- **Containers also know the DNS server of the network interface.** Podman
  copies it from the host. If that is not this host (e.g. the router still
  announces itself), Alpine based containers ask both at once and may not find
  custom records. Let the router announce this host as the DNS server.
- **Firewalls that block outside DNS** need an exception for this host, on
  port 53 over UDP and TCP. If the exception covers IPv4 only, the propagation
  check of Caddy can fail, because it may ask the DNS provider over IPv6. Set
  `caddy_acme_resolvers` to a resolver Caddy can reach, or
  `caddy_acme_propagation_timeout: "-1"`.
