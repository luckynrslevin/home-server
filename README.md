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
sync, ad blocking and single sign-on, on your own domain, with valid certificates,
backed up every night and kept up to date by itself.

➡️ **New here? The [Quickstart](docs/Quickstart.md) leads you step by step from an
empty mini PC to your own server.** You do not need to be a Linux expert, but you
should not be afraid of a terminal.

![The dashboard: every service with its status and last backup](docs/img/Dashboard.png)

> [!NOTE]
> This is a project for a private home server, with a small number of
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
- **A backup you can rely on.** Encrypted, every night, and the way back is
  tested as well.
- **Always up to date.** Security updates of the operating system, new versions
  of the apps and releases of this project install themselves.
- **Little to look after.** After the installation, a mail or the dashboard tells
  you when something needs you.

## What makes it different

Most home server projects are an app store with a web page to manage it. This one
is a **finished, tested system** made of a few selected apps:

- **One file describes the whole server.** A script asks all necessary questions
  and saves address, apps, accounts and passwords in one encrypted config file,
  which you keep in your password manager. Installing the operating system and
  everything else from it is fully automatic. After a broken disk, the same file
  and the last backup bring the server back.
- **Isolation as the default.** Every app runs in rootless containers under a
  Linux user of its own. Only where that is impossible, such as AirPlay, does a
  container run as root.
- **Real certificates, no open ports.** Every app has its own address with a
  Let's Encrypt certificate, issued through your DNS provider. Phones and
  browsers accept it without any setup.
- **One login for most apps.** Signing in once opens the dashboard,
  photos and documents, and signing out closes them all. Each person has an
  account. A few things keep a login of their own, such as apps on a phone or TV.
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

Always deployed, without a web page: `os-base` (packages, podman 5, automatic
security updates). The services below build on it.

### Deployed

| Service | Purpose | Container images | Volumes (backup) |
|---|---|---|---|
| **Dashboard** | Generated status page showing every deployed service, its container, related volumes and last backup time. Admins see how the last backup went and can start one. | — (static HTML rendered on host) | — |
| **Caddy** | Mandatory front-door reverse proxy. Issues real Let's Encrypt certs for every web UI via DNS-01 against your DNS provider (deSEC, do.de, Cloudflare, Hetzner, Duck DNS, IONOS, INWX, netcup, Porkbun bundled). | `ghcr.io/luckynrslevin/caddy-acme:2` (custom build with bundled DNS-01 plugins) | <ul><li>`caddy-data` — LE certs (auto-renewed, not backed up)</li><li>`caddy-config` — not backed up</li><li>`caddy-etc` — not backed up</li></ul> |
| **Authelia** | Optional single sign-on for the web UIs, with `admin` and an account per person ([docs](docs/SSO-Bootstrap.md)). | `ghcr.io/authelia/authelia:4.39` | <ul><li>`authelia-data` — backed up</li></ul> |
| **Technitium DNS** | Network-wide DNS ad/tracker blocking, local names and recursive resolution with DNSSEC, no third-party DNS server involved. Web console at `https://dns.<caddy_domain>`. Successor of Pi-hole + Unbound. | `docker.io/technitium/dns-server:15.6.2` | <ul><li>`technitium-config` — backed up</li><li>`technitium-logs` — not backed up</li></ul> |
| **Shairport-sync** | AirPlay audio receiver for iOS/macOS devices. | `docker.io/mikebrady/shairport-sync:latest` | — (stateless) |
| **Syncthing** | Peer-to-peer file synchronization between household devices. | `ghcr.io/syncthing/syncthing:2` | <ul><li>`syncthing-config` — backed up</li><li>`syncthing-data` — backed up</li></ul> |
| **Immich** | Photo & video backup with iOS/Android auto-upload, timeline, albums and sharing at `https://photos.<caddy_domain>`. Machine learning (smart search, faces) is off by default (`immich_ml_enabled`). Minor versions install themselves; major versions, Postgres and Valkey change with a release of this project. | <ul><li>`ghcr.io/immich-app/immich-server:v4`</li><li>`ghcr.io/immich-app/postgres:19-vectorchord1.5.0`</li><li>`docker.io/valkey/valkey:9`</li><li>`ghcr.io/immich-app/immich-machine-learning:v4` (optional)</li></ul> | <ul><li>`immich-data` — backed up</li><li>`immich` (Postgres) — backed up</li><li>`immich-thumbs`, `immich-encoded-video`, `immich-ml-cache`, `immich-cache` — regenerable, not backed up</li></ul> |
| **Paperless-NGX** | Document management with OCR + full-text search. Optional SFTP sidecar for scanner auto-ingest (`paperless_sftp_ingest_enabled`). | <ul><li>`ghcr.io/paperless-ngx/paperless-ngx:3.6`</li><li>`public.ecr.aws/docker/library/postgres:16-trixie`</li><li>`public.ecr.aws/docker/library/redis:7-alpine`</li><li>`docker.io/gotenberg/gotenberg:8`</li><li>`docker.io/atmoz/sftp:latest`</li></ul> | <ul><li>`paperless-data` — backed up</li><li>`paperless-export` — backed up</li><li>`paperless-redis-data` — backed up</li><li>`paperless-media` — backed up</li><li>`paperless` (Postgres) — backed up</li><li>`paperless-consume`, `paperless-sftp-*` — runtime, not backed up</li></ul> |
| **Jellyfin** | Media server for movies, TV and music with native iOS/tvOS clients. Videos can stay on the NAS, mounted read-only. | `ghcr.io/jellyfin/jellyfin:12` | <ul><li>`jellyfin-config` — backed up</li><li>`jellyfin-media` — backed up (restored only on request)</li></ul> |
| **Backup** | Host-side service. Encrypted nightly backup of every service to the NAS with restic (default 02:00), driven by the per-role `backup_manifest`. | — (no container — runs as a systemd timer) | — |

### Planned applications / features

In the order in which they are planned. The list comes from the [open `planned-app` issues](https://github.com/luckynrslevin/home-server/issues?q=is%3Aissue+is%3Aopen+label%3Aplanned-app); to propose something new, open an issue with that label.

<!-- planned-app-start -->
- [Add Music Assistant back](https://github.com/luckynrslevin/home-server/issues/390) (#390)
- [Add Home Assistant role](https://github.com/luckynrslevin/home-server/issues/204) (#204)
- [Add Nextcloud back](https://github.com/luckynrslevin/home-server/issues/391) (#391)
- [Add Tailscale back](https://github.com/luckynrslevin/home-server/issues/392) (#392) (maybe)
- [Add IoT stack role (Mosquitto + InfluxDB + Grafana + Telegraf)](https://github.com/luckynrslevin/home-server/issues/206) (#206) (maybe)
- [Add Mealie role](https://github.com/luckynrslevin/home-server/issues/205) (#205) (maybe)
<!-- planned-app-end -->

---

## Alternatives & Comparison

What sets this project apart from most other home server projects:

| | **This project** | Most other home server projects |
|---|---|---|
| **Apps** | A predefined selection of apps | A wide choice of apps, many installed with one click |
| **Setup** | ✅ One configuration script asks all necessary questions and saves everything in one file; the installation from that file is fully automatic. You get a running, usable system: upload your documents and photos, and seamlessly connect the Paperless and Immich apps on your iPhone | Install the operating system, then a home server platform, add the apps one by one, set up and connect the reverse proxy and certificates, add single sign-on to avoid multiple accounts and logins, take care of the backup, and handle minor app updates and major release changes, including possible migrations, yourself |
| **Reverse proxy and certificates** | ✅ Built in: every app gets its own address with a publicly trusted certificate, no open ports | Apps on port numbers, self-made certificates to trust on each device, or a proxy to set up yourself |
| **Sign-in** | ✅ One login for most apps | An account in every app |
| **Updates** | ✅ Automatic installation of minor releases at night; major ones on your click, after a backup | By hand, or automatic without a way back |
| **Backup** | ✅ Every night, encrypted, databases included, with the matching app versions | Partial, or yours to set up |
| **Restore** | ✅ The whole server on new hardware, tested before each release | Manual steps |
| **Isolation** | ✅ Rootless containers, a Linux user of its own for each app | Containers run by one service with root rights |
| **Administration** | ✅ Plain systemd and Ansible, readable without this project | A control panel of its own that holds the setup |

---

## Technical Architecture

The target system is built around a small number of well-defined
components that together provide a predictable and maintainable
platform. It leverages **podman containers** (both rootless and
rootful) and **podman quadlets** for native systemd integration —
every application is wired into the host's boot and shutdown
sequence, scheduled container updates, and the backup flow.

![Technical architecture](docs/diagrams/technical.svg)

<!-- Drawn by scripts/render-diagrams.py -->

Backup: every night one encrypted [restic](https://restic.net) snapshot per app on a storage of your choice (NFS), with its volumes, database dumps and image versions, as declared in each role's `backup_manifest`.

The same system from an **automation perspective** — who does what,
and in which order, to bring a fresh box up to a fully-deployed
homeserver:

![Automation architecture](docs/diagrams/automation.svg)

<!-- Drawn by scripts/render-diagrams.py -->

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
  `mount.nfs` helper needed for the NAS-backed media (jellyfin) and
  backup/restore flows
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
