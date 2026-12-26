# NAS setup (Synology, DSM 7.x)

One-time operator setup so the project's backup script can write to
the NAS, and the NAS keeps daily snapshots of each host's backup share.
The backups have a history of their own (restic); the snapshots protect them
from being deleted by an attacker on the server. Repeat for every home-server host.

The home server never connects to the NAS via SSH — snapshots are
scheduled entirely on the NAS side (step 4).

Prereq: NAS volume must be **Btrfs** (Storage Manager → Storage shows
the underlying filesystem). Without Btrfs there are no snapshots.

## 1. Enable NFSv4

DSM → Control Panel → File Services → **NFS**: enable the NFS service and set
the maximum protocol to **NFSv4** or higher. The backup and the restore mount
with `vers=4`.

## 2. Create a per-host shared folder

DSM → Control Panel → Shared Folder → **Create**:

| Field | Value |
|---|---|
| Name | `backup-<host>`  (e.g. `backup-homeserver`, `backup-homeserver2`) |
| Volume | the Btrfs volume |
| Description | "Home-server backup target — <host>" |
| Hide this shared folder in 'My Network Places' | yes (preference) |
| Enable Recycle Bin | **no** — useless for NFS deletes, just wastes space |
| Encrypt this shared folder | no (the backups are encrypted already) |

After create → **Edit** → **NFS Permissions** → Create:
| Field | Value |
|---|---|
| Hostname or IP | the host's IP (e.g. `192.168.1.231`) |
| Privilege | Read/Write |
| Squash | `Map all users to admin` *(no_root_squash equivalent — needed because the backup script runs as root)* |
| Security | `sys` |
| Enable async | yes |
| Allow connections from non-privileged ports | no |

Repeat the NFS rule for each home-server host that should write to
this share (typically only one — the host the share is named after).

## 3. Install Snapshot Replication

Package Center → install **Snapshot Replication**. No configuration
yet — we set policy in step 4.

## 4. Per-share snapshot schedule

Snapshot Replication → **Snapshots** tab → select `backup-<host>` →
**Settings**:

- **Schedule** tab — disable the hourly default. Add one rule:
  - Daily, **after** the backup window. With the default
    `backup_time: "02:00:00"`, **05:00** leaves a generous margin for
    slow nights. If you change `backup_time`, move the snapshot
    accordingly.
- **Retention** tab — **Advanced**:
  - Daily: **7**
  - Weekly: **4**
  - (optional) Monthly: **3**

Save. Snapshot Replication should now show the schedule for the share;
the first snapshot appears after the next scheduled run.

> If a backup run is still in progress or failed when the snapshot is
> taken, that snapshot may hold a partial run. The earlier backups in it are
> complete all the same.

## Future hosts

For each new home-server host: repeat step 2 (create share + NFS
perms) and step 4 (snapshot schedule).
