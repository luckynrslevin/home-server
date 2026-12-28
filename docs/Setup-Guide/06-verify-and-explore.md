# Step 6 — Verify & explore

> **Setup Guide** · Step 6 of 6 · ▰▰▰▰▰▰ 100% · ~53 min spent · ~2 min to go
> [← Step 5: Run homeserver.sh](05-run-setup.md) · **Step 6: Verify & explore**

You're ~2 minutes from a working homeserver. ☕

## Verify

### 1. Open the dashboard

From your **laptop's** browser:

```
https://<domain>/
```

(`<domain>` is the `caddy_domain` from Step 1, e.g.
`https://home.example.com/`.)

You should see:

- The **dashboard page** listing every service you deployed, with
  status / container image / volumes / last backup time.
- A **green padlock** in the address bar — no certificate
  warning, no "this site is unsafe" prompt.
- No need to install anything on your laptop. The certs are real
  Let's Encrypt; every device trusts them out of the box.

If you see a padlock — congratulations, you're done. 🎉

### Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| **DNS doesn't resolve** the subdomain | Your laptop isn't using the homeserver as DNS, OR you haven't picked Technitium in the service list | Set your laptop's DNS to the homeserver's IP, or add the homeserver to your router's DHCP DNS server. |
| **Cert warning** | Caddy's first cert issuance hadn't completed yet when you opened the URL | Wait 1–2 min; reload. If still wrong, check `journalctl --user -u caddy -n 50` on the server for an ACME error. |
| **Some subdomains work, others fail with `SSL_ERROR_INTERNAL_ERROR_ALERT`** | One subdomain's cert hasn't been issued yet — Caddy issues one cert per name (apex + each reverse-proxied subdomain) and they trickle in on first deploy. | Wait ~2 min and reload. If still failing, check `sudo -u webproxy XDG_RUNTIME_DIR=/run/user/1011 podman logs caddy` for the failed name. Closes the apex+wildcard race that was [#170](https://github.com/luckynrslevin/home-server/issues/170). |
| **Connection refused** | Server's firewall not yet open on 443 | Run `~/home-server/homeserver.sh apply` on the server. |

## Explore

Click any tile on the dashboard to open that service's UI. A few
good first stops:

With single sign-on (`authelia`) you log in once, as `admin` or one of your other accounts, with
the passwords from your config file. See
[SSO-Bootstrap.md](../SSO-Bootstrap.md).

- **Technitium DNS** (`https://dns.<domain>/`) — see the queries already
  being filtered. User `admin`, password `technitium_admin_password`.
- **Syncthing** (`https://syncthing.<domain>/`) — set up a folder share
  between this server and your laptop / phone. Password:
  `syncthing_admin_password`.
- **Immich** (`https://photos.<domain>/`) — install the iOS or Android app,
  point it at this address, start uploading. Without single sign-on: user
  `admin@<domain>`, password `immich_admin_password`.
- **Paperless-NGX** (`https://paperless.<domain>/`) — drop a PDF into the
  consume folder, watch OCR + tagging happen. Without single sign-on: user
  `admin`, password `paperless_admin_password`.
- **Jellyfin** (`https://jellyfin.<domain>/`) — point it at
  your media library (if you set up NFS in Step 3 / inventory),
  install the iOS / tvOS / Android client.
- **Music Assistant** (`https://music.<domain>/`) — point
  it at your music collection in Jellyfin (built-in provider) and
  add streaming services.

## Optional — remote access via Tailscale

Want to reach your homeserver while travelling? Enable
**Tailscale** — it gives every device a stable IP on a private
mesh VPN, no router config, no port forwarding. Then
`https://paperless.<domain>/` works from a café in Tokyo
the same as it works on your home Wi-Fi.

➡️ **[Tailscale-DNS-Setup.md](../Tailscale-DNS-Setup.md)** (~10 min
admin-console click-through)

## You're done

| Step | Status | Time |
|---|---|---|
| 1 — deSEC account | ✅ done | ~5 min |
| 2 — SMTP account | ✅ done | ~5 min |
| 3 — Install OS | ✅ done | ~20–60 min |
| 4 — SSH & sudo | ✅ done | ~3 min |
| 5 — Run homeserver.sh | ✅ done | ~20 min |
| 6 — Verify & explore | ✅ done | ~2 min |

Total: **~55–95 min** to your own homeserver. Welcome to owning
your data.

## Where to next

- **Add more devices** — install the Immich / Syncthing / Jellyfin /
  Music Assistant mobile apps, point them at your subdomain.
- **Change something later** (add a service, new SMTP password): run
  `homeserver-config.sh ~/homeserver.yml` again on your laptop, save the file
  in your password manager, copy it to the server and run
  `~/home-server/homeserver.sh apply ~/homeserver.yml`.
- **Upgrade** — `homeserver.sh upgrade` moves to the latest release within
  the current major version and applies it.
- **Backup / restore** — `homeserver.sh backup` triggers a backup now;
  `homeserver.sh restore` restores the latest NAS backup.
- **Read the role docs** in `roles/apps/<service>/README.md` for
  tuning knobs.
- **Watch the project repo** for new services landing (Home
  Assistant, Mealie are on the roadmap).
- **Report any rough edges** — this is still an early-days
  project; PRs and issues welcome.

[← Back to the guide index](README.md)
