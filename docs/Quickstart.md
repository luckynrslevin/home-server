# Quickstart

The fast path: get a working homeserver in under an hour, running
the setup directly on the server itself. No separate Ansible
control machine needed. Installing a dedicated machine from scratch? The
[unattended install](../scripts/alma10-iso/README.md) does it from a USB
stick, including the OS.

> [!TIP]
> Looking for a step-by-step wizard with progress bars instead of
> a single long page? Start with the
> **[Setup Guide](Setup-Guide/README.md)**.

## Prerequisites

You need an **AlmaLinux 9** machine you can SSH into, with these
two properties:

1. SSH login as a **non-root user** (e.g. `ds`, `admin`, your
   first name — anything but `root`).
2. That user has **passwordless sudo** (`ALL=(ALL) NOPASSWD:ALL` in
   `/etc/sudoers.d/`).

If you don't have that yet, pick one of the install methods below
and come back when you do:

- **[Kickstart on bare metal](Install-Kickstart.md)** — unattended
  AlmaLinux 9 install from USB or PXE on a mini-PC / NUC / repurposed
  laptop. Best when you have hardware in front of you and want
  reproducibility.
- **[VPS in the cloud](Install-VPS.md)** — pick AlmaLinux 9 at
  Hetzner / DigitalOcean / OVH / Linode, configure SSH access at
  VM-create time.
- **[Manual install on hardware](Install-Manual.md)** — the
  AlmaLinux 9 Anaconda installer, click-through. Slowest but
  works on any hardware.

## Networking

Whichever install path you pick, the box must be a **direct host on
your home network** — not behind an additional NAT layer. If you're
using a VM (UTM, VirtualBox, Proxmox, …), configure it with
**bridged networking** so it gets its own IP address from your home
router, just like a physical machine.

Services like AirPlay (Shairport-sync) and DNS (Technitium) rely on
mDNS / Bonjour discovery and direct LAN connectivity, and won't work
correctly behind a NAT or on a virtual host-only network.

Also: pin the server's IP via a **DHCP reservation on your router**.
Several roles assume the server's LAN IP is stable (Caddy reverse
proxy hostnames, local DNS records). Lease drift will
eventually break them.

## Step 1 — SSH in as your sudo user

```bash
ssh youruser@<server-ip>
```

Confirm passwordless sudo works:

```bash
sudo -n true && echo "OK: sudo without password works"
```

If that prints `OK`, you're good. If it asks for a password,
configure the `NOPASSWD:ALL` sudoers drop-in first.

## Step 2 — Create the config file

One file describes the whole server: domain, services, accounts and every
password. Create it on your **laptop** (Linux with `git`, `python3-yaml` and
`openssl`):

```bash
git clone https://github.com/luckynrslevin/home-server.git
home-server/scripts/alma10-iso/homeserver-config.sh ~/homeserver.yml
```

The script asks questions and generates the secrets. The first questions
(disk, keyboard, network, ...) are only used by the
[unattended install](../scripts/alma10-iso/README.md); accept their defaults
if the OS is installed already. [config.example.yml](config.example.yml)
shows a complete file.

> [!IMPORTANT]
> The file contains all secrets in plain text. Save it in your **password
> manager**: that copy is the master, and all you need to rebuild the server.

## Step 3 — Apply it on the server

```bash
scp ~/homeserver.yml youruser@<server-ip>:
ssh youruser@<server-ip>
curl -fsSL https://raw.githubusercontent.com/luckynrslevin/home-server/main/homeserver.sh -o /tmp/homeserver.sh
bash /tmp/homeserver.sh apply ~/homeserver.yml && rm ~/homeserver.yml
```

`apply` installs Ansible and podman, clones this repo to `~/home-server`,
stores the config as `~/.config/homeserver/config.yml` (mode 600) and deploys
everything. It asks nothing and takes about 20 minutes.

When it finishes, open `https://<caddy_domain>/` to see the dashboard, with a
green padlock: the certificates are from Let's Encrypt, so no device needs
extra setup.

## Step 4 — Day-2 commands

On the server, in `~/home-server`:

```bash
./homeserver.sh apply [<file>]         # apply a changed config (without a file: the stored one)
./homeserver.sh remove <service>       # remove a service, keep its data
./homeserver.sh remove <service> --purge   # remove it with its data and secrets
./homeserver.sh upgrade                # newest release of the current major version (also done every night)
./homeserver.sh upgrade --major        # next major version, see Releases.md
./homeserver.sh backup                 # run the backup now
./homeserver.sh restore                # restore everything from the latest NAS backup
./homeserver.sh uninstall              # remove all containers, service users and the checkout
./homeserver.sh --help
```

**To change something** (add a service, other domain, new SMTP password): run
`homeserver-config.sh ~/homeserver.yml` again on your laptop, save the file in
your password manager, copy it to the server and `apply` it. Existing values
are offered as defaults, secrets for new services are generated.

Most app admin passwords in the file are only used when the app is first
installed. To change one later, change it in the app and in the file. Accounts
in `sso_users` are the exception: they follow the file.

`remove` and `upgrade` also change the stored file, so update your master copy
afterwards.

## Run single playbooks (optional)

`apply` leaves a normal Ansible checkout in `~/home-server`. Its inventory is
the stored config file:

```bash
cd ~/home-server
ansible-playbook playbooks/technitium.yml
ansible-playbook playbooks/site.yml --tags verify
```

## Troubleshooting

If `homeserver.sh apply` stops, fix the cause and run it again. Every role
can be repeated safely.

For role-specific issues, each role has its own README under
`roles/<name>/README.md` with debugging notes.

## Resetting the host

To wipe all home-server artifacts and start fresh (does **not**
remove system packages or your primary user):

```bash
homeserver.sh uninstall
```
