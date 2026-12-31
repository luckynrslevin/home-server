# Storage for the backup

The server writes its backups every night to another device in your home
network. Any storage that offers a folder through **NFS version 4** will do: a
NAS of any make, or another Linux computer with a disk. The files are encrypted
before they leave the server.

## What the storage must offer

| | |
|---|---|
| Protocol | NFS, version 4 |
| Folder | one for each home server, named `backup-<host name>`, for example `backup-homeserver` |
| Access | read and write, only for the address of the home server |
| Users | The backup runs as `root`. Either map **all** users to one that may write to the folder ("all squash"), or do not restrict `root` ("no root squash"). The first is the safer one. |
| Address | fixed, for example through a DHCP reservation on the router |
| Space | at least twice the size of your photos and documents |

Turn off a recycle bin for this folder; it only takes up space. The storage does
not have to encrypt the folder. The home server never signs in to the storage,
it only uses this folder.

## Set it up

**On a NAS**, in its web page: turn on NFS with version 4, create the shared
folder and add an NFS permission for the address of the home server with the
values above. The manual of the maker names the menus.

**On a Linux computer**, install the NFS server (`nfs-kernel-server` on Ubuntu and
Debian, `nfs-utils` on Fedora and AlmaLinux), create the folder, give it to a
user, and export it. With the user and group number 1000 and the home server at
`192.168.1.10`:

```bash
sudo mkdir -p /srv/storage/backup-homeserver
sudo chown 1000:1000 /srv/storage/backup-homeserver
echo '/srv/storage/backup-homeserver 192.168.1.10(rw,all_squash,anonuid=1000,anongid=1000,no_subtree_check)' | sudo tee /etc/exports.d/homeserver.exports
sudo systemctl enable --now nfs-server
sudo exportfs -ra
```

A firewall on that computer must let NFS (port 2049/tcp) through.

## Values for the config file

`homeserver-config.sh` asks for them:

| Question | Key | Example |
|---|---|---|
| NAS hostname | `backup_nas_hostname` | `nas`; a short name of your choice |
| NAS IP address | `backup_nas_ip` | `192.168.1.20` |
| Path on the NAS above the folder ... | `backup_nas_volume` | `/srv/storage`: without the folder `backup-<host name>` itself, as the storage exports it |

Not sure about the path? The storage tells you:

```bash
showmount -e 192.168.1.20
```

If it says `/srv/storage/backup-homeserver`, the answer is `/srv/storage`.

## Test it

After the installation, on the home server:

```bash
~/home-server/homeserver.sh backup
```

| Message | Cause |
|---|---|
| `access denied` | The permission is for another address, or the path is wrong. |
| `Permission denied` while writing | The user that `root` is mapped to may not write to the folder. |
| `Connection refused`, `timed out` | NFS is off, a firewall blocks it, or the address is wrong. |

## Protect the backups against an attacker (recommended)

Whoever takes over the home server could delete the backups as well. If the
storage can make **snapshots** of the folder on its own schedule, let it: the
home server cannot reach them.

- Once a day, **after** the backup, for example at 05:00 (the backup starts at
  02:00, `backup_time`).
- Keep 7 daily and 4 weekly ones, if you like 3 monthly ones.

A snapshot taken while a backup is running may hold a part of that run; the
earlier backups in it are complete.
