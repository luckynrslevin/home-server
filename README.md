<div align="center">

<img src="roles/platform/dashboard/files/brand/icon.svg" alt="" width="96">

<h1>Home Server</h1>

<strong>Own your photos, documents and network.</strong>

<p>
<a href="https://github.com/luckynrslevin/home-server/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/luckynrslevin/home-server?logo=github&label=release&color=b8432c"></a>
<a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0a7bbb"></a>
<a href="https://luckynrslevin.github.io/home-server/"><img alt="Documentation" src="https://img.shields.io/badge/docs-luckynrslevin.github.io%2Fhome--server-17505c?logo=readthedocs&logoColor=white"></a>
<a href="https://almalinux.org/"><img alt="AlmaLinux 10" src="https://img.shields.io/badge/AlmaLinux-10-2f6b77?logo=almalinux&logoColor=white"></a>
<a href="https://docs.podman.io/en/latest/markdown/podman-systemd.unit.5.html"><img alt="Podman Quadlets" src="https://img.shields.io/badge/Podman-Quadlets-892ca0?logo=podman&logoColor=white"></a>
</p>

</div>

Turns an empty mini PC into a complete home server: photos, documents, file
sync, ad blocking and one login, on your own domain, with valid certificates,
backed up every night and kept up to date by itself.

➡️ **New here? The [Quickstart](docs/Quickstart.md) leads you step by step from an
empty mini PC to your own server.** You do not need to be a Linux expert, but you
should not be afraid of a terminal.

![The dashboard: every service with its status and last backup](docs/img/Dashboard.png)

> [!NOTE]
> This is a private project for one server at home, with a small number of
> users. Every release passes an automatic test of the whole installation.
> Read the notes of a major release before you install it, and keep a backup.

> [!IMPORTANT]
> **Made for your home network.** The apps are reachable from your LAN, or from
> outside through a VPN, for example the one built into your router. The VPN is
> not part of this project. Do not forward ports from the internet to the server.

## Goals

Installing a single app is easy. The work is in everything around it: valid
certificates, a safe sign-in, updates, backups, and getting it all back after a
broken disk. This project does that part, once and for all apps.

- **Your data stays with you.** Photos, documents and files are on your own
  hardware, not in a cloud with a growing monthly bill.
- **A private network for the family.** Ads and trackers are blocked for every
  device, and names are resolved without a third-party DNS server.
- **Safe without extra effort.** Every connection is encrypted, every app is
  behind a sign-in, and no port is opened to the internet.
- **Access from anywhere.** On the road through a private network between your
  own devices (Tailscale), never through an open port. *Not available on
  AlmaLinux 10 yet.*
- **A backup you can rely on.** Encrypted, every night, and the way back is
  tested as well.
- **Always up to date.** Security updates of the operating system, new versions
  of the apps and releases of this project install themselves.
- **Little to look after.** After the installation, a mail or the dashboard tells
  you when something needs you.

## What makes it different

Most home server projects are an app store with a web page to manage it. This one
is a **finished, tested system** made of a few selected apps:

- **One file describes the whole server.** Address, apps, accounts and passwords
  are in one encrypted config file in your password manager. A USB stick made from it
  installs the operating system and everything else without a question. After a
  broken disk, the same stick and the last backup bring the server back.
- **Isolation as the default.** Every app runs in rootless containers under a
  Linux user of its own. Only where that is impossible, such as AirPlay, does a
  container run as root.
- **Real certificates, no open ports.** Every app has its own address with a
  Let's Encrypt certificate, issued through your DNS provider. Phones and
  browsers accept it without any setup.
- **One login.** Signing in once opens the dashboard, photos and documents, and
  signing out closes them all. Each person has an account.
- **Backup and restore belong to every app.** Databases are saved consistently,
  together with the app versions that fit them.
- **Updates with a way back.** Minor releases install themselves at night. A
  major one waits for your click on the dashboard and makes a backup first.
- **No heavy control panel.** The dashboard is a plain page. systemd runs the
  containers and Ansible sets them up, both of which you can use and read
  without this project.

**The price for that:** the choice of apps is small and opinionated, there is no
app store, and changes are made in a file and not with a mouse. If you want to
try out many apps with one click, one of the projects below suits you better.

---

## Getting Started

| | |
|---|---|
| **[Quickstart](docs/Quickstart.md)** | Your first server, step by step: domain, USB stick, installation, first backup. About an hour of your time, plus waiting. |
| [Install on an existing system](docs/Install-Existing-System.md) | A rented server, a virtual machine or a system you installed by hand |
| [Unattended install](scripts/alma10-iso/README.md) | Reference for the USB stick and the config file |
| [Releases](docs/Releases.md) | How updates arrive, and the way back |
| [Restore](roles/platform/backup/README.md#restore) | Get data back, or move to new hardware |
| [Single sign-on](docs/SSO-Bootstrap.md) | Accounts and what they may do |

More: [DNS provider](docs/DNS-Provider.md) · [mail](docs/SMTP-Setup.md) ·
[storage for the backup](docs/Backup-Storage.md) · [tests](docs/Testing.md) ·
[adding a service](docs/PLATFORM-CONTRACT.md#adding-a-new-role)

---

## Services

Always deployed: `os-base` (packages, podman 5, automatic security updates).
Optional: `os-tailscale` (mesh VPN; not yet on AlmaLinux 10). They have no web
page; the services below build on them.

### Deployed

| Service | Purpose | Container images | Volumes (backup) |
|---|---|---|---|
| **Dashboard** | Generated status page showing every deployed service, its container, related volumes and last backup time. | — (static HTML rendered on host) | — |
| **Caddy** | Mandatory front-door reverse proxy. Issues real Let's Encrypt certs for every web UI via DNS-01 against your DNS provider (deSEC, do.de, Cloudflare, Hetzner, Duck DNS, IONOS, INWX, netcup, Porkbun bundled). | `ghcr.io/luckynrslevin/caddy-acme:2` (custom build with bundled DNS-01 plugins) | <ul><li>`caddy-data` — LE certs (auto-renewed, not backed up)</li><li>`caddy-config` — not backed up</li><li>`caddy-etc` — not backed up</li></ul> |
| **Authelia** | Optional single sign-on for the web UIs, with `admin` and an account per person ([docs](docs/SSO-Bootstrap.md)). | `ghcr.io/authelia/authelia:4.39` | <ul><li>`authelia-data` — backed up</li></ul> |
| **Technitium DNS** | Network-wide DNS ad/tracker blocking, local names and recursive resolution with DNSSEC, no third-party DNS server involved. Web console at `https://dns.<caddy_domain>`. Successor of Pi-hole + Unbound. | `docker.io/technitium/dns-server:15.6.2` | <ul><li>`technitium-config` — backed up</li><li>`technitium-logs` — not backed up</li></ul> |
| **Shairport-sync** | AirPlay audio receiver for iOS/macOS devices. | `docker.io/mikebrady/shairport-sync:latest` | — (stateless) |
| **Syncthing** | Peer-to-peer file synchronization between household devices. | `ghcr.io/syncthing/syncthing:2` | <ul><li>`syncthing-config` — backed up</li><li>`syncthing-data` — backed up</li></ul> |
| **Immich** | Photo & video backup with iOS/Android auto-upload, timeline, albums and sharing at `https://photos.<caddy_domain>`. Machine learning (smart search, faces) is off by default (`immich_ml_enabled`). Minor versions install themselves; major versions, Postgres and Valkey change with a release of this project. | <ul><li>`ghcr.io/immich-app/immich-server:v4`</li><li>`ghcr.io/immich-app/postgres:19-vectorchord1.5.0`</li><li>`docker.io/valkey/valkey:9`</li><li>`ghcr.io/immich-app/immich-machine-learning:v4` (optional)</li></ul> | <ul><li>`immich-data` — backed up</li><li>`immich` (Postgres) — backed up</li><li>`immich-thumbs`, `immich-encoded-video`, `immich-ml-cache`, `immich-cache` — regenerable, not backed up</li></ul> |
| **Paperless-NGX** | Document management with OCR + full-text search. Optional SFTP sidecar for scanner auto-ingest (`paperless_sftp_ingest_enabled`). | <ul><li>`ghcr.io/paperless-ngx/paperless-ngx:3.6`</li><li>`public.ecr.aws/docker/library/postgres:16-trixie`</li><li>`public.ecr.aws/docker/library/redis:7-alpine`</li><li>`docker.io/gotenberg/gotenberg:8`</li><li>`docker.io/atmoz/sftp:latest`</li></ul> | <ul><li>`paperless-data` — backed up</li><li>`paperless-export` — backed up</li><li>`paperless-redis-data` — backed up</li><li>`paperless-media` — backed up</li><li>`paperless` (Postgres) — backed up</li><li>`paperless-consume`, `paperless-sftp-*` — runtime, not backed up</li></ul> |
| **Backup** | Host-side service. Encrypted nightly backup of every service to the NAS with restic (default 02:00), driven by the per-role `backup_manifest`. | — (no container — runs as a systemd timer) | — |

### Planned applications / features

This list is generated from the [open `planned-app` issues](https://github.com/luckynrslevin/home-server/issues?q=is%3Aissue+is%3Aopen+label%3Aplanned-app) on GitHub and refreshed by a workflow whenever an issue is opened, closed, or (un)labeled. To propose something new, open an issue with the `planned-app` label.

<!-- planned-app-start -->
- [Add Home Assistant role](https://github.com/luckynrslevin/home-server/issues/204) (#204)
- [Add Mealie role](https://github.com/luckynrslevin/home-server/issues/205) (#205)
- [Add IoT stack role (Mosquitto + InfluxDB + Grafana + Telegraf)](https://github.com/luckynrslevin/home-server/issues/206) (#206)
- [Add Uptime Kuma role](https://github.com/luckynrslevin/home-server/issues/207) (#207)
<!-- planned-app-end -->

---

## Alternatives & Comparison

Honest, side-by-side feature matrix. Contributions welcome — open
an issue or PR if your favourite solution is missing or a rating
looks off.

**Legend:** **+** delivered out of the box · **o** partial /
manual / requires extra setup · **−** absent or actively contrary

| Feature | **This project** | [**Coolify**](https://coolify.io) | [**Umbrel**](https://umbrel.com) | [**CasaOS**](https://casaos.io) | [**YunoHost**](https://yunohost.org) |
|---|:---:|:---:|:---:|:---:|:---:|
| Polished web UI for daily ops | o | + | + | + | + |
| Curated application catalog (one-click install) | o | + | + | + | + |
| Built-in SSO / LDAP across all installed apps | o <br>*(optional Authelia: OIDC or login gate)* | − | − | − | + |
| Ready-made VPS image at common hosters | − | + | o | o | o |
| One-command install of the *whole* stack | + | o | + | + | + |
| Mandatory HTTPS for every service via real Let's Encrypt certs | + | o | o | − | + |
| Tailscale / mesh-VPN integration first-class | o <br>*(not yet on AlmaLinux 10)* | o | + | o | − |
| **Rootless / per-app-user isolation by default** | + | − | − | − | o |
| Per-app systemd integration (`systemctl`, `journalctl`, dep ordering) | + | − | − | − | + |
| Automatic container/app release updates | + | − | − | − | o |
| Automatic OS security updates | + | − | o | o | + |
| Built-in scheduled backup workflow | + | − | + | − | + |
| Tested, fully automated restore from scratch | + | − | o | − | + |
| Zero control-plane RAM overhead on the home server | + | − | − | − | − |
| Easy to extend with services *outside* the catalog | + | + | − | + | o |
| Ready-made hardware appliance you can buy | − | − | + | o | − |

**Notes worth flagging:**

- **Rootless matters.** Coolify runs as root and so do all deployed containers — full rootless Docker is an [open feature request](https://github.com/coollabsio/coolify/issues/2387). The [Jan 2026 CVE batch](https://thehackernews.com/2026/01/coolify-discloses-11-critical-flaws.html) (3× CVSS 10.0, including unauthenticated root SSH key disclosure) demonstrates the cost of that default.
- **App-update model on Umbrel** is deliberately manual — apps don't auto-update so you can review each release. In practice [many apps lag well behind upstream](https://community.umbrel.com/t/umbrel-update-policy-many-apps-are-not-up-to-date/17208).
- **Lifecycle integration** — Coolify, Umbrel, and CasaOS all rely on Docker restart policies (`unless-stopped` etc.) for container lifecycle. No dependency ordering (e.g. wait for the NFS mount before starting an app), no per-app systemd unit, no `journalctl -u <app>`. Coolify's own control plane has had [host-reboot bugs](https://github.com/coollabsio/coolify/issues/5933).
- **Umbrel Bitcoin focus** — heavily oriented toward Bitcoin / Lightning use cases. Excellent if you want that; complexity tax if you don't.
- **CasaOS backup/restore** is an [open community feature request](https://github.com/IceWhaleTech/CasaOS/discussions/175), not a shipped capability. App updates are also limited — apps installed from the store are [bound to specific releases](https://github.com/IceWhaleTech/CasaOS/discussions/744).
- **YunoHost is fundamentally different** — apps are *not* containerized; they install directly into the host as system packages, each running as its own dedicated system user behind a shared NGINX + LDAP + SSO stack. That's why it gets credit for built-in SSO and per-app systemd integration but only `o` on isolation (no namespace boundaries), and why "extend outside the catalog" is harder (you'd be manually packaging an app into the YunoHost integration model).

---

## Technical Architecture

The target system is built around a small number of well-defined
components that together provide a predictable and maintainable
platform. It leverages **podman containers** (both rootless and
rootful) and **podman quadlets** for native systemd integration —
every application is wired into the host's boot and shutdown
sequence, scheduled container updates, and the backup flow.

![Technical architecture](docs/diagrams/technical.svg)

<!-- Source: docs/diagrams/technical.d2 — render with `d2 docs/diagrams/technical.d2 docs/diagrams/technical.svg` -->

Backup: every night one encrypted [restic](https://restic.net) snapshot per app on a storage of your choice (NFS), with its volumes, database dumps and image versions, as declared in each role's `backup_manifest`.

The same system from an **automation perspective** — who does what,
and in which order, to bring a fresh box up to a fully-deployed
homeserver:

![Automation architecture](docs/diagrams/automation.svg)

<!-- Source: docs/diagrams/automation.d2 — render with `d2 docs/diagrams/automation.d2 docs/diagrams/automation.svg` -->



Optionally, **Tailscale** connects your devices and the homeserver in a **virtual network**, so that the services can be reached from anywhere. The storage for the backup does not have to be part of it; it only needs to be reachable from the homeserver for backup and restore. The role does not support AlmaLinux 10 yet.

![Tailscale architecture](docs/diagrams/tailscale.svg)

<!-- Source: docs/diagrams/tailscale.d2 — render with `d2 docs/diagrams/tailscale.d2 docs/diagrams/tailscale.svg` -->


---

### 1. Base Operating System – AlmaLinux

AlmaLinux 10 is the operating system, installed by the USB stick and used by the end-to-end test, due to:
- A long, predictable lifecycle (10 years per major release)
  with no surprise feature churn between minor versions
- Bug-for-bug compatibility with RHEL — every operational pattern,
  package, and SELinux policy translates directly
- Strong SELinux integration out of the box
- Mature container tooling — **podman ≥ 5** with native systemd
  **quadlet** unit support and rootless containers, shipped in stock
  `appstream` (no third-party COPR required)
- **nfs-utils** in stock `baseos` — every host gets the
  `mount.nfs` helper needed for the backup and restore
  flows
- Free and community-governed, with no commercial subscription
  required

This choice ensures the system remains **secure, current, and aligned
with enterprise Linux best practices**, while still being suitable for
home use — and avoids the ~13-month Fedora release treadmill on a
machine that should "just work" for years.

---

### 2. Configuration Management – Ansible

All post-installation configuration is handled using **Ansible**, ensuring the system converges into a known desired state.

Ansible is responsible for:
- System configuration and hardening
- User and group management
- Container runtime setup
- Service configuration and lifecycle management

This approach treats the system as **infrastructure as code**, enabling version control, review, and repeatable execution.

---

### 3. Container-First Workload Model

All applications and services are deployed as containers using two complementary execution models.

#### Rootful Containers
Used for:
- Infrastructure-level services
- Networking-sensitive workloads
- Services requiring elevated privileges

#### Rootless Containers
Used for:
- User-scoped services
- Isolated application stacks
- Improved security through least-privilege execution

Each container deployment is:
- Fully automated via Ansible
- Declarative and reproducible
- Independent of manual user interaction

Persistent data is stored in explicitly defined volumes, allowing:
- Clean separation between OS and application data
- Straightforward backup and restore processes

---

## Non-Goals

The following items are explicitly **out of scope** for this project:

- Running a general-purpose desktop environment on the server
- Manual, ad-hoc configuration changes on the host system
- Hosting production-grade, high-availability workloads
- Complex multi-node orchestration platforms (e.g. Kubernetes)
- Cloud-specific tooling or managed services dependencies
- Long-term in-place OS upgrades without reprovisioning

The guiding principle is **rebuild over repair**: if the system drifts, it should be reinstalled and redeployed automatically rather than manually fixed.

## License

[MIT](LICENSE). The font of the web pages, Figtree, has its own license
([OFL](roles/platform/dashboard/files/brand/figtree-OFL.txt)); the apps keep the
licenses of their projects.
