# Step 5 — Run homeserver.sh

> **Setup Guide** · Step 5 of 6 · ▰▰▰▰▰▱ 83% · ~33 min spent · ~22 min to go
> [← Step 4: SSH & sudo](04-ssh-and-sudo.md) · **Step 5: Run homeserver.sh** · [Step 6: Verify →](06-verify-and-explore.md)

The longest step (~20 min), but most of it is unattended: ~5 minutes of
questions on your laptop, then the server works on its own.

## 1. Create the config file — on your laptop

One file describes the whole server. On a Linux machine with `git`,
`python3-yaml` and `openssl`:

```bash
git clone https://github.com/luckynrslevin/home-server.git
home-server/scripts/alma10-iso/homeserver-config.sh ~/homeserver.yml
```

Have these ready:

| Question | Value | From step |
|---|---|---|
| DNS provider, domain, API token | your provider, e.g. `home.example.com` | 1 |
| SMTP host, user, password | your mail provider and app password | 2 |
| Which services? | y/N per service | — |
| Single sign-on accounts | e-mail and password of `admin` and of each account you add, or Enter to generate a password | — |

The questions about disk, keyboard and network are only for the
[unattended install](../../scripts/alma10-iso/README.md). Accept the defaults,
the OS is installed already. All other passwords are generated.
[config.example.yml](../config.example.yml) shows a complete file.

> [!IMPORTANT]
> The file contains all secrets in plain text. Save it in your **password
> manager** now: that copy is the master, and all you need to rebuild the
> server.

## 2. Apply it — on the server

Copy the file from your laptop, then log in:

```bash
scp ~/homeserver.yml youruser@<server-ip>:
ssh youruser@<server-ip>
```

On the server:

```bash
curl -fsSL https://raw.githubusercontent.com/luckynrslevin/home-server/main/homeserver.sh -o /tmp/homeserver.sh
bash /tmp/homeserver.sh apply ~/homeserver.yml && rm ~/homeserver.yml
```

It asks nothing. **~15–20 min**; you can step away.

## What happens

- Installs Ansible and podman and clones this project to `~/home-server`.
- Stores the config as `~/.config/homeserver/config.yml`, readable only by
  your user. The server is deployed from this file.
- deSEC: writes the two A records. Other providers: checks that the records
  from step 1 exist.
- Deploys every service you picked and tests each one.
- Caddy gets one Let's Encrypt certificate per site through your DNS provider,
  so no port of your router has to be opened.
- Technitium answers your domain with the server's address on your LAN.

If it stops with an error, fix the cause and run
`~/home-server/homeserver.sh apply` again.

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
