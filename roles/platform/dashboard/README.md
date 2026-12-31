# dashboard

Generates a static HTML status page summarizing every deployed service:
container status, image and image age, available updates, per-container
mounted volumes, last backup timestamp, and a clickable link to each
service's web UI. Driven by a `systemd` timer that re-renders every 15
minutes.

The HTML is written to `/var/www/dashboard/` and served by the
[caddy](../caddy/README.md) role.

## Auto-discovery contract

Nothing to configure. Every 15 minutes the generator
(`/usr/local/bin/home-server-dashboard.py`) reads:

- `/etc/home-server-dashboard.json`, written by the role at deploy time from
  the host's variables (no secrets): `platform_services` + `apps` decide what
  to render, `caddy_domain` builds the public URLs, the optional
  `nas_host_display` is shown next to backup paths.
- `roles/{platform,apps}/<svc>/meta/install.yml` of each enabled
  service:
  - `display_name` → name on the card
  - `dashboard.text`, `dashboard.icon` (optional) → a few words and the icon
    on the card, see [META-SCHEMA.md](../../META-SCHEMA.md)
  - `side_effects.my_linux_users` (sole entry) → rootless user (the
    generator `su`s into this user for podman queries)
  - `side_effects.caddy_reverse_proxy_services` → public URLs (one
    per non-hidden entry)
- Per container (live, via `podman inspect`): image, image age, update
  status, and the volumes actually mounted in *that* container (volume-
  type mounts only; bind mounts are filtered out).

Adding a service needs no dashboard-specific work: the next deploy rewrites
the JSON file.

## Look

Everything is in `files/brand/`, copied to `/var/www/dashboard/brand/`: plain
CSS, two SVG drawings and a font. No framework, no build step, nothing loaded
from other servers. Caddy serves the folder as `/brand/` on the dashboard and
on `auth.<domain>`, without a sign-in.

| File | For |
|---|---|
| `brand.css` | colours and font, used by both pages |
| `dashboard.css` | the dashboard |
| `signin.css` | the sign-in page of Authelia |
| `street.svg`, `icon.svg` | picture and icon; `favicon.ico` and `icon-180.png` are made from the icon |
| `figtree.woff2` | the font Figtree, licence in `figtree-OFL.txt` |

Authelia itself only accepts another logo. Caddy therefore answers the request
for its stylesheet with two imports: the original and `signin.css`. When a new
version of Authelia renames things, its own look comes back, signing in still
works, and `verify` prints a note.

## URL hints on `caddy_reverse_proxy_services` entries

Each route entry accepts three optional fields that Caddy ignores and
the dashboard consumes:

| Field    | Default                           | Effect |
|----------|-----------------------------------|--------|
| `label`  | subdomain, title-cased            | Link text on the dashboard. |
| `path`   | `/`                               | Appended to the URL — useful for apps whose root isn't the UI (e.g. Pi-hole → `/admin`). |
| `hidden` | `false`                           | `true` keeps the Caddy reverse-proxy route but hides the link from the dashboard. Used for internal subdomains. |

Example (`roles/platform/pihole/meta/install.yml`):

```yaml
side_effects:
  caddy_reverse_proxy_services:
    - { subdomain: pihole, port: 8443, proto: https, path: /admin, label: "Admin UI" }
```

## One page per account

With single sign-on the same address shows two pages:

| Account | Page |
|---|---|
| group `admins` | everything: services, containers, updates, volumes, all links |
| any other | the apps and links it may open, and whether they run |

Routes with `admin_only` (Syncthing, DNS console, devices below) are left out
of the second page. Without Authelia everybody gets the full page.

## Form for new accounts

With Authelia, admins can add a user at the end of their page, see
[docs/SSO-Bootstrap.md](../../../docs/SSO-Bootstrap.md#add-a-user-on-the-dashboard).

| Part | Runs as | Does |
|---|---|---|
| Caddy, `/api/accounts` | `webproxy` | admits admins, adds a token |
| `home-server-accounts.service`, port 9092 | `home-server-accounts`, no rights | stores the request in `/run/home-server-accounts` |
| `home-server-accounts-worker.path` and `.service` | admin user | checks it, edits the config file, runs `playbooks/accounts.yml` |

The port is not open in the firewall. Local processes can reach it, but not
without the token (`/etc/home-server-accounts.token`, derived from
`authelia_session_secret`).

## Backup

With the backup role, the admins' page has a section *Backup*: whether the last
run succeeded (with the errors if not), how long it took, the next one, the free
space on the storage, and per app the newest backup that succeeded, its size and
the number kept, which opens to the date and size of each. The figures come from `/var/lib/home-server-backup-status.json`,
which the backup program writes; the dashboard needs no password of the backups.

With the form for new accounts (single sign-on) there is a button *Back up now*.
It starts the same run as at night. The request carries nothing:

| Part | Runs as | Does |
|---|---|---|
| Caddy, `/api/backup` | `webproxy` | admits admins, adds the token |
| `home-server-accounts.service` | no rights | notes that a backup is wanted |
| `home-server-backup-request.path` and `.service` | root | starts `home-server-backup.service` |

Browsing and restoring stay commands on the server, see
[backup](../backup/README.md#restore).

## Links to other devices

`external_services` in the config file adds the web pages of a router, a NAS
or anything else. The setup script asks for them.

```yaml
external_services:
  - name: Router
    url: https://192.0.2.1
    subdomain: router
  - name: Internet provider
    url: https://www.example.com
```

| Field | Default | Effect |
|---|---|---|
| `name`, `url` | required | Text and target of the link. |
| `subdomain` | none | Caddy serves the page as `https://<subdomain>.<caddy_domain>`, with a real certificate. Without it, the dashboard links straight to `url`. |
| `sso` | `true` | Ask Authelia first, if it is deployed. |
| `admin_only` | `true` | Only accounts in the group `admins`; others do not see the link. For an entry without `subdomain` the default is `false`, and the setting only hides the link. |
| `rewrite_host` | `false` | Send the device its own address as host name. For devices that refuse unknown names, such as a Fritz!Box. |

- The device keeps its own login. Without Authelia that is the only one.
- Phone and desktop apps that talk to the device (e.g. of a NAS) cannot sign
  in at Authelia. Let them use the address of the device itself.
- Caddy does not check the certificate of the device, because these are almost
  always self-signed.
- Use the address of the page itself: if the device redirects from http to
  https or to another port, enter the final address.
- Prefer an IP address. A name must be one this host can resolve.

## Container image

None. Pure host-level Python script + systemd unit + timer.

## Service user

`home-server-accounts` for the form. The generator runs as root via systemd so it can `su` into each
service user and call `podman ps`.

## Secrets

Only the derived token of the form, see above.

## Firewall ports

None — served via [caddy](../caddy/README.md) on port 80.

## Endpoints

- Dashboard: `http://<server-ip>/` (served by caddy).

## Volumes

None of its own. Per-service volumes are listed by querying each
container's `Mounts[]` directly.

## Deployment

```bash
ansible-playbook playbooks/dashboard.yml --limit homeserver
```

The role triggers an immediate refresh (`systemctl start
home-server-dashboard.service`) and enables the timer
(`home-server-dashboard.timer`, every 15 min).

`homeserver.sh` also runs a manual refresh ~30 s after the playbook
finishes so the first page view shows real container state instead of
"all stopped" (rootless containers are still pulling/starting when the
playbook returns).

## Cross-role dependencies

Pairs with [caddy](../caddy/README.md), which serves the generated HTML.
The dashboard works best when most other roles are also deployed —
there's nothing to display otherwise.
