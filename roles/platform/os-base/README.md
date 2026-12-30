# os-base

Universal OS-baseline configuration for every host this project
manages. Runs unconditionally as the **first** role in
`playbooks/site.yml`.

The bootstrap script (`scripts/bootstrap-host.sh`) just opens an
Ansible path; this role is the next layer down: common tools,
security updates, podman 5, system DNS, locale, hostname.

Service roles (caddy, technitium, immich, …) assume podman and the
common tools are present once they run — `os-base` provides that
guarantee.

## Supported distros

| Distro | Notes |
|---|---|
| **Fedora Server** (any current release) | Default repo already ships podman 5; nothing extra needed. |
| **AlmaLinux 9 / Rocky 9 / CentOS Stream 9 / RHEL 9** | 9.4+ ships podman 5.x in stock `appstream`. No extra repo needed by default. Set `os_base_podman_extra_repo: "rhcontainerbot/podman-next"` only if you want the upstream pre-release COPR (currently 6.0.0-dev). |

## Tasks (in order, all idempotent)

1. **podman 5 source** — only when `os_base_podman_extra_repo` is
   set. Off by default (AL9.4+ stock repo already has 5.x). Set
   the variable to e.g. `rhcontainerbot/podman-next` to opt into
   the upstream pre-release COPR.
2. **Common packages** — `bash-completion`, `vim-enhanced`, `tmux`,
   `tree`, `jq`, `wget`, `curl`, `rsync`, `git`, `podman`.
   Configurable list. (`bpytop` lives in EPEL; intentionally not in
   the default set so this role doesn't drag EPEL onto every host.
   Add it per-host via `os_base_packages: ["{{ os_base_packages | default([]) }} + ['bpytop']" }}` after enabling EPEL yourself if you want it.)
3. **dnf-automatic** — installs and enables, configured for
   security-only updates, log to journal.
4. **Shell aliases** — `/etc/profile.d/zz-aliases.sh` (ll, la, ..,
   colors, systemd shortcuts).
5. **Timezone** — default `Europe/Berlin`.
6. **Console keymap** — default `de`.
7. **Hostname** — defaults to `inventory_hostname`.
8. **Rootful `podman-auto-update.timer`** — enabled.
9. **System DNS** — by default untouched: the host uses the DNS that
   DHCP / NetworkManager provides. Opt in to fixed upstreams
   (optionally DNS-over-TLS) with `os_base_dns_servers`; os-base then
   installs `systemd-resolved` and routes every query through them.
   Pi-hole hosts get their own `20-pihole.conf` from the pihole role,
   independent of this setting.

## Variables

See `defaults/main.yml`. Notable knobs:

| Variable | Default | Purpose |
|---|---|---|
| `os_base_packages` | listed above | Override or extend in the config file. |
| `os_base_podman_extra_repo` | `""` | Set to e.g. `rhcontainerbot/podman-next` to enable the upstream pre-release COPR on RHEL-family. Stock repo on AL9.4+ already has podman 5.x. |
| `os_base_dnf_automatic_enabled` | `true` | Set to `false` per-host to opt out of auto security updates. |
| `os_base_dnf_automatic_apply` | `security` | Or `default` for everything. |
| `os_base_dns_servers` | `[]` | Upstream resolvers to pin system-wide. `[]` keeps the DHCP / NetworkManager DNS. Example: Quad9 `["9.9.9.9", "149.112.112.112", "2620:fe::fe", "2620:fe::9"]`. |
| `os_base_dns_hostname` | `""` | DoT SNI hostname, e.g. `dns.quad9.net`. Used with `os_base_dns_over_tls`. |
| `os_base_dns_over_tls` | `false` | `true` = DNS-over-TLS to the servers above (needs outbound TCP 853). |
| `os_base_aliases_enabled` | `true` | Set to `false` to skip the profile.d drop. |
| `os_base_timezone` | `Europe/Berlin` | Any tz database name. |
| `os_base_keymap` | `de` | Any keymap from `localectl list-keymaps`. |
| `os_base_hostname` | `inventory_hostname` | Override only when OS hostname must differ from Ansible inventory name. |

## Verifying the host

After a deploy:

```bash
systemctl is-enabled dnf-automatic-install.timer    # → enabled
podman --version                                    # → podman version 5.x.x
timedatectl | grep "Time zone"                      # → Europe/Berlin
localectl status | grep "VC Keymap"                 # → VC Keymap: de
hostnamectl --static                                # matches inventory
resolvectl status | grep "DNS Servers"              # pinned upstreams, or DHCP DNS if none set
ll                                                  # alias works in fresh shell
```

To confirm name resolution works (and, when upstreams are pinned,
which server answers):

```bash
resolvectl query ghcr.io
resolvectl status | grep -A3 "Global"
```

## Deferred work (separate PRs)

- Refactor the 7 service roles that duplicate the rootless-user +
  linger + per-user `podman-auto-update.timer` block. Move that
  pattern into a reusable `tasks/create_rootless_user.yml` here and
  have service roles `include_tasks` it.
- Add Debian/Ubuntu support (alternate task file gated on
  `ansible_os_family`). Not needed yet — every host runs RHEL family.
