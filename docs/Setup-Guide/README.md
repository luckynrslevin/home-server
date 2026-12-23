# Setup Guide

> **Setup Guide** · Index · ▱▱▱▱▱▱ 0% · ~55–95 min total

Welcome. By the end of this guide you'll have a fully-deployed
homeserver reachable from your laptop at
`https://<your-domain>/` — green padlock, no warnings, no
per-device cert install. The dashboard shows every service that's
running and lets you click straight into Technitium, Syncthing,
Paperless, Immich, Jellyfin, Music Assistant.

> [!TIP]
> Installing a dedicated machine from scratch? After steps 1 and 2, the
> **[unattended install](../../scripts/alma10-iso/README.md)** replaces
> steps 3 to 5: one config file, one USB stick, no questions.

> [!NOTE]
> Prefer one long page over a wizard? See
> **[Quickstart](../Quickstart.md)** — same path, denser format.

## What you'll do

| # | Step | Time | What you'll have at the end |
|---|---|---|---|
| 1 | [DNS provider](01-DNS-provider.md) | ~5 min | A domain at a supported DNS provider, two A records, and an API token in your clipboard. ([deSEC walkthrough](01-deSEC-account.md) for existing deSEC users) |
| 2 | [SMTP account](02-smtp-account.md) | ~5 min | A mail provider + app-specific password for the homeserver to send notifications. |
| 3 | [Install the OS](03-install-os.md) | ~20–60 min | AlmaLinux 9 booted on your hardware or VPS, SSH-reachable. |
| 4 | [SSH & sudo](04-ssh-and-sudo.md) | ~3 min | A working SSH session as a non-root user with passwordless sudo. |
| 5 | [Run homeserver.sh](05-run-setup.md) | ~20 min | One config file, the full stack deployed, certs issued, services running. |
| 6 | [Verify & explore](06-verify-and-explore.md) | ~2 min | You're logged into the dashboard. Done. |

**Total budget:** ~55–95 min depending on which OS install method you
pick in Step 3.

## Prerequisites

Before you start, make sure you have:

- A piece of hardware to run the homeserver on (mini-PC, NUC, old
  laptop, or a cloud VPS). 4 GB RAM minimum, 8 GB+ recommended.
- A laptop or desktop on the same network — you'll use it to SSH
  into the server and to load the dashboard.
- An internet connection (the server needs it to fetch packages
  and renew certificates).
- ~1 hour of unrushed time.

## Start

➡️ **[Step 1: Set up your DNS provider](01-DNS-provider.md)**
