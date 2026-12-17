# NAS setup (Synology, DSM 7.x)

One-time operator setup so the project's backup script can write to
the NAS, and the NAS keeps daily point-in-time snapshots of each
host's backup share. Repeat for every home-server host.

The home server never connects to the NAS via SSH — snapshots are
scheduled entirely on the NAS side (step 3).

Prereq: NAS volume must be **Btrfs** (Storage Manager → Storage shows
the underlying filesystem). Without Btrfs there are no snapshots.

## 1. Create a per-host shared folder

DSM → Control Panel → Shared Folder → **Create**:

| Field | Value |
|---|---|
| Name | `backup-<host>`  (e.g. `backup-homeserver`, `backup-homeserver2`) |
| Volume | the Btrfs volume |
| Description | "Home-server backup target — <host>" |
| Hide this shared folder in 'My Network Places' | yes (preference) |
| Enable Recycle Bin | **no** — useless for NFS deletes, just wastes space |
| Encrypt this shared folder | no (operator preference; backups already include vault secrets) |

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

## 2. Install Snapshot Replication

Package Center → install **Snapshot Replication**. No configuration
yet — we set policy in step 3.

## 3. Per-share snapshot schedule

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
> taken, that snapshot may hold a partial run — restore from the
> previous day's snapshot instead. The failure mail of the backup
> script tells you which nights are affected.

## Migrating from the SSH snapshot trigger

Earlier versions triggered a snapshot via SSH after each backup
(`backup_nas_snapshot_*` vars, removed in #301). After upgrading:

1. Make sure the daily schedule from step 3 is in place.
2. Delete `backup_nas_snapshot_user`, `backup_nas_snapshot_port` and
   `backup_nas_snapshot_key_path` from
   `inventory/host_vars/<host>/20-extras.yml` (they are ignored now).
3. Optional cleanup:
   - NAS: delete the `homeserver-backup` user, remove
     `/etc/sudoers.d/snapshot-trigger`, disable SSH if nothing else
     needs it.
   - Home server: `sudo rm /root/.ssh/nas-snapshot /root/.ssh/nas-snapshot.pub`

## Future hosts

For each new home-server host: repeat step 1 (create share + NFS
perms) and step 3 (snapshot schedule).
