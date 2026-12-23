# syncthing

[Syncthing](https://syncthing.net) — continuous file synchronization
between your devices. Web UI on port 8384.

## Container image

`ghcr.io/syncthing/syncthing:2`

## Login

The web UI has its own login, user `admin` (`syncthing_gui_user`) with the
password `syncthing_admin_password` from the config file. It is set only while the
GUI has no password, so a password changed in the UI is kept. With Authelia the
site is also limited to the group `admins`, so you sign in twice.

## Service user

`syncthg` (UID/GID 1003) — rootless. Note the abbreviated username
(8-char limit on legacy systems).

## Variables

| Variable                     | Default | Purpose                                  |
|------------------------------|---------|------------------------------------------|
| `syncthing_gui_port`         | `8384`  | Web UI HTTPS port.                       |
| `syncthing_listen_port`      | `22000` | Sync protocol port (peer-to-peer).       |
| `syncthing_discovery_port`   | `21027` | Local discovery (UDP broadcast).         |

## Secrets

None. Syncthing generates its own device identity and API key on
first start; set the admin password via the web UI on first visit
at `https://<server-ip>:8384`.

## Firewall ports

- **22000/tcp** + **22000/udp** — sync protocol
- **21027/udp** — local discovery

The web UI on port 8384 is **not** exposed in the firewall — access it
via Caddy at `https://syncthing.<caddy_domain>`.

## Endpoints

- Web UI: `https://syncthing.<caddy_domain>`

## Volumes

- `systemd-syncthing-config` — `config.xml`, device certificate +
  private key, sync index database.
- `systemd-syncthing-data` — the synced folders themselves.

Splitting these means the data volume can be backed up with `rsync`
(big, mostly-static) while the config is tarred (small, hot).

## Deployment

```bash
ansible-playbook playbooks/syncthing.yml --limit homeserver
```

## Restoring a previous Syncthing identity

The backup of `systemd-syncthing-config` holds the device ID, the keys, the GUI
password and the sync index. After deploying the role:

```bash
ansible-playbook playbooks/restore.yml --tags syncthing
```
