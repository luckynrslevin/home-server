# Step 5 — Run homeserver.sh

> **Setup Guide** · Step 5 of 6 · ▰▰▰▰▰▱ 83% · ~33 min spent · ~22 min to go
> [← Step 4: SSH & sudo](04-ssh-and-sudo.md) · **Step 5: Run homeserver.sh** · [Step 6: Verify →](06-verify-and-explore.md)

The longest step (~20 min), but most of it is unattended. ~3
minutes of your attention up front, ~17 minutes of "container
images pull and services start" you can use to make coffee.

## Heads-up on the prompts

`homeserver.sh` is interactive. It will ask you for:

| Prompt | What to paste | From Step |
|---|---|---|
| **deSEC subdomain** (without `.dedyn.io`) | `mydomain` | 1 |
| **deSEC API token** | the long opaque string | 1 |
| **SMTP relay** (optional but recommended) | host / username / app-password | — |
| **Which services to deploy?** | y/N per service (defaults are sensible) | — |

Have your deSEC values from Step 1 ready in your clipboard /
notes.

> [!TIP]
> The SMTP prompt accepts skipping (`n`), but several apps
> (Nextcloud password resets, share notifications, Paperless
> notifications) need a working relay to be useful day-to-day.
> See [SMTP-Setup.md](../SMTP-Setup.md) for picking a provider
> (Mailbox.org / Posteo / etc.) and generating an app password.

## Run homeserver.sh

In your SSH session on the server:

```bash
curl -fsSL https://raw.githubusercontent.com/luckynrslevin/home-server/main/homeserver.sh \
  -o /tmp/homeserver.sh && bash /tmp/homeserver.sh
```

> [!IMPORTANT]
> Run this **on the server** (i.e. inside the SSH session from
> Step 4) — not on your laptop. **The script provisions the
> machine it runs on.**

### What you'll see

Roughly in order:

1. **Prereqs install** — Ansible, podman, python3.11, EPEL — about
   ~1 min.
2. **Repo clone** — pulls this project into `~/home-server`.
3. **Vault setup** — generates or asks for a vault password
   (encrypts your deSEC token at rest).
4. **The prompts** — server IP, hostname, deSEC subdomain + token,
   service picker.
5. **Deploy** — Ansible runs. **~15–20 min**. You can step away;
   the script doesn't need more input after the prompts.

## What homeserver.sh does behind the scenes

- Writes the wildcard A record (`*.<sub>.dedyn.io → <server LAN
  IP>`) to deSEC via API. (One less manual step in the deSEC
  dashboard.)
- Generates your split-layout inventory under
  `~/home-server/inventory/host_vars/<hostname>/` — one file per
  section (`00-services.yml`, `10-caddy.yml`, `30-smtp.yml`,
  `40-pihole.yml`, …, plus `apps/<svc>.yml` per deployed app),
  with vault-encrypted secrets in the relevant files. See
  `inventory/examples/homeserver.example/README.md` for the
  layout contract.
- If you provide a private overlay repo URL, the inventory is
  written there and selective symlinks (`inventory/hosts.yml` and
  `inventory/host_vars`) point the public clone at the overlay
  — secrets stay out of the public repo.
- Runs `ansible-playbook playbooks/site.yml --limit <hostname>`
  against your box, deploying every role you picked.
- Caddy issues one Let's Encrypt cert per site name (apex + each
  reverse-proxied subdomain) via DNS-01 against deSEC — no
  inbound port forwarding needed.
- Pi-hole gets a wildcard local DNS record so LAN clients resolve
  the subdomain to your homeserver's IP.

## Time check

| Step | Status | Time |
|---|---|---|
| 1 — deSEC account | ✅ done | ~5 min |
| 2 — SMTP account | ✅ done | ~5 min |
| 3 — Install OS | ✅ done | ~20–60 min |
| 4 — SSH & sudo | ✅ done | ~3 min |
| 5 — Run homeserver.sh | in progress | ~20 min |
| 6 — Verify & explore | next | ~2 min |

➡️ **[Step 6: Verify & explore](06-verify-and-explore.md)**
