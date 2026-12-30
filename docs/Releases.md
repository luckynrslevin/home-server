# Releases

The version of this project on a host is `home_server_release` in its config
file. A host that names a **release** (`v3.1.0`) is kept up to date as described
here. A host that names a **branch** (`main`) is left alone.

| | Minor release (`v3.0.0` → `v3.1.0`) | Major release (`v3.x` → `v4.0.0`) |
|---|---|---|
| Installed | every night, by itself | when an admin asks for it |
| Shown | in the log | on the dashboard: a note for everybody, a button for admins |
| Backup before | yes | yes, and kept until the next major upgrade |
| Way back | apply the release before | apply the release before **and** restore the backup |

Fixes of the containers themselves arrive independently of this, through
`podman auto-update`.

## What happens

- Every day around noon and after every start, the server asks GitHub for the
  published releases (`home-server-release-check.timer`). Drafts, pre-releases
  and tags without a release do not count. Nothing about the host is sent.
- At night (`home-server-upgrade.timer`, 04:00, after the nightly backup) it
  installs the newest release of its major version.
- The button on the dashboard installs the newest release of the **next** major
  version. Major versions are never skipped: each may convert data for the next.
- Every upgrade waits for `podman auto-update`, makes a backup and then runs
  `homeserver.sh apply -r <release>`. If the backup fails, nothing is changed.
- If an upgrade fails, there is a mail (with `smtp_*` set) and a note for admins
  on the dashboard. The same release is not tried again automatically, unless
  only the backup had failed; the next release is.
- An upgrade that was cut off, for example by a power cut, is reported the same
  way a few minutes after the next start.

After an upgrade, `home_server_release` in the config file on the server has
changed. Update your master copy, or applying it brings the old release back.

## By hand

```bash
homeserver.sh upgrade                     # newest release of this major version
homeserver.sh upgrade --major             # of the next one
homeserver.sh upgrade --without-backup    # host without the backup service
journalctl -u home-server-upgrade         # log of the night and of the button
```

## Settings

| Key in the config file | Default | |
|---|---|---|
| `home_server_auto_upgrade` | `true` | `false`: no minor releases at night |
| `home_server_upgrade_time` | `"04:00:00"` | start, within 15 minutes; after the backup |
| `home_server_releases_url` | this project on GitHub | list of releases in GitHub's format, for forks and tests |

The button needs single sign-on, like the form for new accounts. Without it the
dashboard names the command.

## The way back from a major release

An app cannot open data that a newer version has converted. So:

```bash
homeserver.sh apply -r v3.4.0     # the release before
homeserver.sh restore             # the newest backup made by v3.x
```

Do both right after each other: in between, an app whose database was converted
runs with an empty one. The converted database is moved to
`/home/<app>/postgres-<version>-<date>`; delete it when everything works.

Every backup notes the release that made it. `restore` only takes backups of the
installed major version; `ansible-playbook playbooks/restore.yml -e
restore_any_release=true` takes any. What was added after the upgrade is lost.

## Making a release

A release is **major** if it converts data, needs a step by hand or has no simple
way back, for example a new major version of Immich or of a database. Everything
else is minor and reaches every host the following night: publish it only after
`scripts/proxmox-test/run.sh` has passed on that commit.

1. Tag the tested commit and publish a GitHub release (`vX.Y.Z`). A tag alone
   reaches nobody.
2. In the notes of a major release, say what changes for the users, how long the
   services are away, and what has to be done by hand.
