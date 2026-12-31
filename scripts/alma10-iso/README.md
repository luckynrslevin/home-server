# Unattended install: USB stick → running home server

> Installing for the first time? Follow the
> [Quickstart](../../docs/Quickstart.md). This page is the reference: what the
> scripts do, where secrets end up, how to change a host later.

One config file per host. From it, `build-iso.sh` builds an AlmaLinux 10 USB
stick that installs the OS without questions and, on first boot, runs
`homeserver.sh apply` on the same config.
[config.example.yml](../../docs/config.example.yml) shows a complete file.

```
homeserver-config.sh  ──►  <host>.yml  ──►  build-iso.sh  ──►  USB stick
 (questions, secrets)      (password        (kickstart with       │
                            manager!)        embedded config)      ▼
                                                     install OS, reboot
                                                               │
                                     first boot: homeserver-firstboot
                                     → homeserver.sh apply
```

## The config file

`<host>.yml` holds **everything** for the host: OS install settings
(`install_*`), release, services, DNS provider token, SMTP credentials and every
generated service password. It is encrypted with `ansible-vault` (AES-256); the
password is in `<host>.yml.key`.

- **Store both in your password manager** (as attachments). They are all you need
  to rebuild the host. Never commit them.
- Read it: `ansible-vault view --vault-password-file <host>.yml.key <host>.yml`.
  A plain file from an earlier version is encrypted the next time
  `homeserver-config.sh` writes it or `apply` stores it.
- Re-running `homeserver-config.sh` on an existing file offers every value as
  default. For generated secrets you choose: keep all (default) or decide one
  by one (keep / regenerate). Changing the DNS provider always asks for a new
  token.
- API tokens containing spaces are rejected (placeholder or paste error).
- The proposed release is the newest tag that contains the unattended
  install, otherwise `main`.
- New roles are picked up automatically: secrets and settings come from
  `roles/*/*/meta/install.yml`.

Where the file and its password are, and when they disappear:

| Copy | Removed by |
|---|---|
| `<host>.yml` and `.key` on your desktop | you — after saving them in the password manager |
| `alma10-<host>-auto.iso` | `build-iso.sh -w` deletes it after writing the stick (`--keep-iso` to keep) |
| `ks.cfg` on the USB stick | the installer overwrites it at the end of the install (on failure: `build-iso.sh --wipe /dev/sdX`) |
| kickstart copies in `/root` and installer logs on the server | `homeserver-firstboot` after a successful install |
| `~/.config/homeserver/config.yml` and `.key` on the server (mode 600) | stay: the host is deployed from them |

**What the encryption does and does not do.** A copy of `<host>.yml` alone is
useless: in a mail, a download folder, a chat or pasted by mistake, and a program
that only searches files for passwords finds nothing in it. It does **not**
protect against somebody who can read your files on the server: the password lies
next to it, so that updates run unattended, and the apps keep some passwords in
their own files.

## Prerequisites (Linux desktop, e.g. Mint/Ubuntu)

```bash
sudo apt install git xorriso isomd5sum mtools python3-yaml openssl ansible-core
git clone https://github.com/luckynrslevin/home-server.git
cd home-server/scripts/alma10-iso
```

AlmaLinux 10 minimal ISO from <https://almalinux.org/get-almalinux/>. Machines
without AVX2 (e.g. Dell OptiPlex 3000 Thin Client, Celeron N5105 / Pentium
N6005) need the **x86_64_v2** build:
`AlmaLinux-10.x-x86_64_v2-minimal.iso`. Compare its SHA-256 with the
`CHECKSUM` file of the mirror.

Before the first install, set up the DNS provider
([docs/DNS-Provider.md](../../docs/DNS-Provider.md))
and an SMTP relay ([docs/SMTP-Setup.md](../../docs/SMTP-Setup.md)).

## 1. Create the config

```bash
./homeserver-config.sh ~/homeserver.yml
```

Questions, in order: host and OS install (hostname, optional DMI model guard,
target disk, admin user + console password, SSH public key, locale, network),
release and services, DNS provider/domain/token, LAN subnet + gateway, SMTP,
then per-service settings. Secrets are generated.

`install_model` is a safety guard: the installer aborts **before touching any
disk** unless the DMI product name contains this string (e.g.
`OptiPlex 3000`). `-` disables the check. `install_disk: auto` picks the first
internal disk (NVMe, then eMMC, then SATA; USB/removable never) and **erases
it**.

## 2. Build the stick

```bash
./build-iso.sh ~/homeserver.yml ~/Downloads/AlmaLinux-10.1-x86_64_v2-minimal.iso -w /dev/sdX
```

`-w` asks you to type the device name to confirm, writes the stick, checks its
label and deletes the ISO. Without `-w` the ISO stays and you write it yourself
(then `shred -u` it).

`./build-iso.sh --ks-only ~/homeserver.yml -o ks.cfg` renders only the
kickstart, e.g. to review it.

> [!CAUTION]
> **The stick and an ISO you keep hold ALL passwords and the key to them!** The
> installer removes them from the stick at the end. If it could not, or if you do
> not install after all, overwrite the stick: `./build-iso.sh --wipe /dev/sdX`!

## 3. Install

1. Boot the server from the stick (OptiPlex: F12 boot menu). The default entry
   starts after 5 s; everything else is unattended, including `dnf upgrade`.
2. The installer wipes the config from the stick and **powers off**.
3. Remove the stick, power on. The first boot runs
   `homeserver-firstboot.service` (takes a while: images, playbooks,
   certificates). Follow it via SSH:

   ```bash
   ssh <admin-user>@<host>
   journalctl -fu homeserver-firstboot     # or ~/homeserver-firstboot.log
   ```

4. On success the service marks itself done
   (`/var/lib/homeserver/firstboot.done`) and never runs again.

If it fails, fix the cause (e.g. a wrong token: `~/home-server/homeserver.sh edit`
on the server) and run
`sudo systemctl restart homeserver-firstboot`.

Then wipe the stick on your desktop: `./build-iso.sh --wipe /dev/sdX` (only
needed if the installer reported that it could not wipe it; harmless otherwise).

## Notes

- **Later changes:** edit the file with `homeserver-config.sh` (it also creates
  secrets for newly selected services), save it in your password manager, copy
  it to the server and run `~/home-server/homeserver.sh apply <file>`, or change
  the stored file there with `homeserver.sh edit`. A branch
  or tag given as `home_server_release` is checked out by `apply`.
- `apply` does not uninstall a service that you removed from the file; use
  `homeserver.sh remove <service> [--purge]` for that. It also removes the
  service (and with `--purge` its secrets) from the stored file, so update
  your master copy afterwards. `homeserver.sh upgrade` moves to the newest
  release of the current major, applies it and stores the new
  `home_server_release` the same way.
- Routers with DNS-rebind protection (OpenWrt, Fritz!Box) must allow the
  server's domain, see the DNS-provider guide.

## Moving a host from the old overlay setup

Hosts installed before the config file (inventory in a private repository,
Ansible Vault) are moved by hand, usually together with a reinstall. Create the
file with `homeserver-config.sh`, then carry these over from the old inventory:

- **Host name:** `install_hostname` is the old `os_base_hostname`. It is part of
  the backup path (`backup-<host>`), so it must not change.
- **User IDs:** if they differ from the role defaults, set
  `my_linux_users_override`, or restored files belong to the wrong user. Changed
  routes go into `caddy_reverse_proxy_services_override`.
- **Secrets:** copy the decrypted values instead of the generated ones. The
  database passwords and `paperless_secret_key` belong to the existing data.
- **Templates:** values are not rendered. Write out `{{ ... }}`, e.g. in
  `paperless_url`.
- **Drop:** Ente keys, `backup_nas_snapshot_*`, `backup_verify_snapshot_*`,
  `ansible_*`, `deploy_services`.
- **Release:** `home_server_release` must contain `inventory/config.py`.
- **Apps:** Jellyfin, Music Assistant and Nextcloud are not part of this release.
  Leave them out of `apps`, or `apply` stops with "unknown service". Their
  backups on the NAS stay as they are; keep them until the app is back. A
  host already on the config file runs `homeserver.sh remove <service>` for each
  of them **before** it moves to this release; the data stays on the host.
- **Sign-in:** Nextcloud is no longer the identity provider for Paperless; see
  [SSO-Bootstrap.md](../../docs/SSO-Bootstrap.md).

Before the move: import Ente photos into Immich
([roles/apps/immich](../../roles/apps/immich/README.md#migrating-from-ente-photos)),
set the daily snapshot schedule on the storage
([Backup-Storage.md](../../docs/Backup-Storage.md)) and run a backup. `apply` refuses to
run while `inventory/host_vars` is still in the checkout. Paperless now tags
documents by the subfolder they were dropped in
(`paperless_consumer_subdirs_as_tags`).

Afterwards, delete the old repository only once everything runs, and revoke the
keys it contained (Tailscale, DNS provider).
