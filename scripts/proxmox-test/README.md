# End-to-end test of the unattended install on Proxmox

`run.sh` installs a server from scratch on a disposable VM, the same way as
[the USB stick](../alma10-iso/README.md) does it, and checks that it works.

```bash
scripts/proxmox-test/run.sh                       # release from testvm.yml
scripts/proxmox-test/run.sh -r <branch-or-tag>    # test something else
```

The server installs the code **from GitHub**, so a branch must be pushed before
`-r` can test it. The ISO is built from the scripts in your local checkout.

## What it does

| Step | Action | Fails when |
|---|---|---|
| 0 | Check the test config | API token contains spaces; an app does not exist in the release |
| 1 | Build the ISO (`build-iso.sh`, no `-w`) outside the repo | build error |
| 2 | Upload it to the ISO storage | upload error |
| 3 | Delete the old test VM (same name, in the test pool), create a new one | the static IP answers although no test VM exists |
| 4 | Wait until `/var/lib/homeserver/firstboot.done` exists | first boot fails or takes longer than `TIMEOUT_MIN` (90) |
| 5 | Apply the stored config again, then run `site.yml --tags verify` | the host does not run from its config file, the second apply or a check fails, or a deployed service ran no check |
| 6 | From this machine: resolve every Caddy site and request it | DNS does not point to the VM, HTTP status is not 200, certificate is for another name |
| 7 | Reboot the VM, run the checks of step 5 and 6 again | no SSH after 5 minutes, a system service failed, or a check fails: something does not start by itself |
| always | Delete the ISO on Proxmox and locally (it contains all secrets) | |

The VM is installed from an encrypted copy of `testvm.yml`. It keeps running for
inspection; the next run replaces it. The host config and its password are on its
disk.

Logs, with secrets masked, are kept in
`~/.cache/claude-proxmox-test/<timestamp>/`.

Services without a `tasks/verify.yml` make step 5 fail. Today `caddy`,
`dashboard`, `paperless-ngx`, `pihole` and `backup` have one.

With `caddy_acme_ca` set to Let's Encrypt staging (recommended: no production
rate limits) the certificate chain is not validated, only the name.

## Setup on Proxmox

A pool for the test VMs, a storage for the ISOs and an API token that can do
nothing else. As root on the Proxmox node (user and token names are examples):

```bash
pveum pool add claude-test
pvesm add dir claude-iso --path /var/lib/vz/claude-iso --content iso
pveum user add claude@pve
pveum user token add claude@pve e2e --privsep 1   # prints the secret once
```

| Path | Roles | Needed for |
|---|---|---|
| `/pool/claude-test` | `PVEVMAdmin`, `PVEPoolUser` | create, start, stop, delete VMs; list the pool |
| `/storage/claude-iso` | `PVEDatastoreAdmin` | upload and delete ISOs |
| `/storage/local-lvm` | `PVEDatastoreUser` | VM disks |
| `/sdn/zones/localnetwork/vmbr0` | `PVESDNUser` | attach the VM to the bridge |

`PVEVMAdmin` lacks `Pool.Audit`; without `PVEPoolUser` the pool members cannot
be listed. With privilege separation the token only gets what **both** the user
and the token are granted:

```bash
grant() { # grant <path> <roles>
  pveum acl modify "$1" --roles "$2" --users claude@pve
  pveum acl modify "$1" --roles "$2" --tokens 'claude@pve!e2e'
}
grant /pool/claude-test              PVEVMAdmin,PVEPoolUser
grant /storage/claude-iso            PVEDatastoreAdmin
grant /storage/local-lvm             PVEDatastoreUser
grant /sdn/zones/localnetwork/vmbr0  PVESDNUser
```

## Setup on the machine that runs the test

```bash
sudo apt install git curl jq openssl openssh-client xorriso isomd5sum mtools python3-yaml ansible-core
```

An AlmaLinux 10 `x86_64_v2` minimal ISO in `~/Downloads` (or `-i <file>`), and
`~/.config/claude-proxmox/` (mode 700; another path: `PVE_CONF_DIR`):

| File | Content |
|---|---|
| `pve.env` | `PVE_URL=https://<proxmox-host>:8006` and `PVE_NODE=<node>`; optional `PVE_POOL`, `PVE_ISO_STORE`, `PVE_DISK_STORE`, `PVE_DISK_GB` (default 64), `PVE_CORES` (default 2) |
| `auth.header` | `Authorization: PVEAPIToken=claude@pve!e2e=<secret>` |
| `ca.pem` | `/etc/pve/pve-root-ca.pem` from the node |
| `id_ed25519`, `.pub` | SSH key only for the test VM (`ssh-keygen -t ed25519`) |
| `testvm.yml` | host config from [`homeserver-config.sh`](../alma10-iso/README.md) |

In `testvm.yml` use `install_network: static` with a free address, your own
public key as `install_ssh_pubkey`, a domain of its own and the staging CA.
`run.sh` puts both keys on the VM: `id_ed25519` for the test and yours.

Point DNS records for that domain and its subdomains to the test VM's address.
The router must allow private addresses for this domain (DNS-rebind
protection).

## Backup and restore

`restore-test.sh` runs on the VM that `run.sh` installed. It adds data to the
apps, backs up to a local NFS share, **deletes all app data**, deploys again,
restores and checks the data (about 12 minutes). It refuses to run without the
staging CA in the host config.

```bash
scripts/proxmox-test/restore-test.sh --wipe-all-app-data
```

## Upgrades

`upgrade-test.sh` also runs on that VM, with data in the apps. It publishes
made-up releases to this host only and checks that minor ones are installed at
night, a failing backup or release is handled, and a major one is installed
through the button on the dashboard and can be taken back. It takes about an
hour or longer, depending on the size of the backups.

```bash
scripts/proxmox-test/upgrade-test.sh --install-test-releases
```

With `smtp_*` in the config file, the failures it provokes send real mails.
