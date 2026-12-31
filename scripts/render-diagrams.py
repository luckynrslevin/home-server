#!/usr/bin/env python3
"""Draw the two diagrams of the README in the look of the dashboard.

Usage: python3 scripts/render-diagrams.py   (writes docs/diagrams/*.svg)
Colours, font, street and app icons are those of roles/platform/dashboard."""
import base64
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
BRAND = ROOT / "roles/platform/dashboard/files/brand"
OUT = ROOT / "docs/diagrams"

GROUND, INK, QUIET, LINE = "#eef6f5", "#12343b", "#48646a", "#d3e2e2"
PETROL, BRICK, LIGHT, SKY, TINT, WHITE = "#17505c", "#b8432c", "#ffd257", "#a9d8e2", "#dcecee", "#ffffff"


def text(x, y, content, size=15, weight=400, fill=INK, anchor="start"):
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="{anchor}">{content}</text>')


def box(x, y, width, height, fill=WHITE, radius=16, stroke="none", shadow=False):
    return (f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" fill="{fill}" '
            f'stroke="{stroke}"{" filter=" + chr(34) + "url(#shadow)" + chr(34) if shadow else ""}/>')


def icon(x, y, path, size=44, back=TINT, line=PETROL):
    scale = (size - 16) / 32
    return (box(x, y, size, size, back, 12) +
            f'<path transform="translate({x + 8} {y + 8}) scale({scale:.3f})" d="{path}" fill="none" '
            f'stroke="{line}" stroke-width="{2 / scale * 0.9:.2f}" stroke-linecap="round" stroke-linejoin="round"/>')


def app_icon(layer, role):
    meta = (ROOT / "roles" / layer / role / "meta/install.yml").read_text()
    return re.search(r'icon: "([^"]+)"', meta).group(1)


def arrow(path):
    return (f'<path d="{path}" fill="none" stroke="{BRICK}" stroke-width="2.5" stroke-dasharray="7 6" '
            'stroke-linecap="round" marker-end="url(#head)"/>')


def street(x, y, width, height):
    """The houses of the dashboard's header, cut to a strip."""
    art = re.sub(r"^.*?<svg[^>]*>|</svg>\s*$", "", (BRAND / "street.svg").read_text(), flags=re.S)
    return (f'<svg x="{x}" y="{y}" width="{width}" height="{height}" viewBox="0 175 1280 245" '
            f'preserveAspectRatio="xMidYMax slice">{art}</svg>')


def page(width, height, title, parts):
    font = base64.b64encode((BRAND / "figtree.woff2").read_bytes()).decode()
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{title}" '
        'font-family="Figtree, system-ui, sans-serif">',
        f'<title>{title}</title>',
        '<defs>',
        "<style>@font-face{font-family:Figtree;font-weight:400 800;"
        f"src:url(data:font/woff2;base64,{font}) format('woff2')}}</style>",
        '<filter id="shadow" x="-10%" y="-10%" width="120%" height="130%">'
        f'<feDropShadow dx="0" dy="3" stdDeviation="6" flood-color="{INK}" flood-opacity=".12"/></filter>',
        f'<marker id="head" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
        f'<path d="M0 0L10 5L0 10z" fill="{BRICK}"/></marker>',
        '</defs>',
        box(0, 0, width, height, GROUND, 20),
        *parts, '</svg>', ''])


def technical():
    p = []
    # The server: the street as its roof, the containers, the operating system.
    p.append(box(24, 24, 650, 670, WHITE, 18, shadow=True))
    p.append('<clipPath id="roof"><path d="M24 118V42a18 18 0 0 1 18-18h614a18 18 0 0 1 18 18v76z"/></clipPath>')
    p.append(f'<g clip-path="url(#roof)">{box(24, 24, 650, 94, SKY, 0)}{street(24, 30, 650, 88)}</g>')
    p.append(box(44, 40, 176, 38, WHITE, 19))
    p.append(text(132, 66, "Home server", 20, 800, anchor="middle"))

    p.append(text(48, 150, "Rootless containers", 17, 800))
    p.append(text(48, 171, "one Linux user per app, each with its own volumes", 14, fill=QUIET))
    apps = [("Immich", "photos", "apps", "immich"), ("Paperless-ngx", "documents", "apps", "paperless-ngx"),
            ("Syncthing", "file sync", "apps", "syncthing"), ("Caddy", "HTTPS proxy", None, None),
            ("Authelia", "sign-in", "platform", "authelia"), ("Technitium", "DNS", "platform", "technitium"),
            ("Jellyfin", "music, films", "apps", "jellyfin")]
    for n, (name, what, layer, role) in enumerate(apps):
        x, y = 48 + (n % 3) * 204, 188 + (n // 3) * 74
        path = app_icon(layer, role) if role else "M16 4l11 4v8c0 7-5 10-11 12C10 26 5 23 5 16V8zM11 16l4 4 7-8"
        p += [box(x, y, 194, 62, WHITE, 14, LINE), icon(x + 9, y + 9, path),
              text(x + 62, y + 28, name, 15, 800), text(x + 62, y + 47, what, 13, fill=QUIET)]

    p.append(text(48, 440, "Rootful container", 17, 800))
    p.append(text(48, 461, "only where rootless is not possible", 14, fill=QUIET))
    p += [box(48, 476, 194, 62, WHITE, 14, LINE), icon(57, 485, app_icon("apps", "shairportsync")),
          text(110, 504, "Shairport Sync", 15, 800), text(110, 523, "AirPlay audio", 13, fill=QUIET)]

    p.append(box(40, 558, 618, 120, PETROL, 14))
    p.append(text(60, 589, "AlmaLinux 10", 18, 800, WHITE))
    for x, y, width, name in ((60, 604, 170, "podman quadlets"), (240, 604, 92, "systemd"),
                              (342, 604, 96, "firewalld"), (448, 604, 90, "SELinux"),
                              (60, 640, 130, "NFS client"), (200, 640, 240, "automatic security updates")):
        p += [box(x, y, width, 28, "#2f6b77", 14), text(x + width / 2, y + 19, name, 13.5, 600, WHITE, "middle")]

    # The storage
    p.append(box(764, 164, 172, 316, WHITE, 18, shadow=True))
    p.append(text(850, 200, "NAS", 20, 800, anchor="middle"))
    p.append(f'<path d="M796 244v92c0 10 24 18 54 18s54-8 54-18v-92" fill="{TINT}" stroke="{PETROL}" stroke-width="2.5"/>')
    p.append(f'<ellipse cx="850" cy="244" rx="54" ry="18" fill="{WHITE}" stroke="{PETROL}" stroke-width="2.5"/>')
    p.append(f'<path d="M796 275c0 10 24 18 54 18s54-8 54-18M796 306c0 10 24 18 54 18s54-8 54-18" fill="none" stroke="{PETROL}" stroke-width="2.5"/>')
    p.append(text(850, 389, "restic backup", 16, 800, anchor="middle"))
    for y, line in ((412, "encrypted"), (432, "one snapshot per"), (452, "app and night")):
        p.append(text(850, y, line, 13.5, fill=QUIET, anchor="middle"))
    p.append(arrow("M678 300H754"))
    p.append(text(719, 286, "backup", 13.5, 800, BRICK, "middle"))
    return page(960, 718, "The home server: containers on AlmaLinux, backups on a NAS", p)


def automation():
    p = []
    # What goes in
    p.append(box(24, 92, 320, 150, WHITE, 18, shadow=True))
    p.append(icon(44, 112, "M11 9L4 16l7 7M21 9l7 7-7 7M19 6l-6 20"))
    p.append(text(102, 131, "Public repository", 17, 800))
    p.append(text(102, 151, "luckynrslevin/home-server", 13.5, fill=QUIET))
    p.append(text(44, 193, "Ansible playbooks and roles that install", 14))
    p.append(text(44, 214, "and configure the applications", 14))

    p.append(box(24, 270, 320, 150, WHITE, 18, shadow=True))
    p.append(icon(44, 290, "M8 4h11l6 6v18H8zM19 4v6h6M13 20a3 3 0 1 0 6 0a3 3 0 1 0-6 0M16 17v-3", back=LIGHT, line=INK))
    p.append(text(102, 309, "Your config file", 17, 800))
    p.append(text(102, 329, "encrypted", 13.5, fill=QUIET))
    p.append(text(44, 371, "All settings, accounts and secrets.", 14))
    p.append(text(44, 392, "The master copy is in your password manager.", 14))

    # What happens on the server
    p.append(box(456, 24, 480, 464, WHITE, 18, shadow=True))
    p.append(text(480, 62, "Home server", 20, 800))
    steps = [(84, 92, "1", "Fresh AlmaLinux", ["installed by hand or from the USB stick"]),
             (204, 142, "2", "homeserver.sh apply", ["installs podman and Ansible,", "fetches the latest release,",
                                                    "runs the playbooks on the server itself"]),
             (374, 92, "3", "Everything is running", ["with nightly backups and updates"])]
    for y, height, number, title, lines in steps:
        middle = number == "2"
        p.append(box(480, y, 432, height, PETROL if middle else GROUND, 14))
        p.append(f'<circle cx="514" cy="{y + 34}" r="17" fill="{LIGHT if middle else PETROL}"/>')
        p.append(text(514, y + 40, number, 16, 800, INK if middle else WHITE, "middle"))
        p.append(text(544, y + 40, title, 17, 800, WHITE if middle else INK))
        for n, line in enumerate(lines):
            p.append(text(544, y + 66 + n * 22, line, 14, fill=WHITE if middle else QUIET))
    p.append(arrow("M696 178V196"))
    p.append(arrow("M696 348V366"))
    p.append(arrow("M348 167C420 167 405 250 470 250"))
    p.append(arrow("M348 345C420 345 405 296 470 296"))
    return page(960, 512, "How a fresh machine becomes the home server", p)


for name, draw in (("technical", technical), ("automation", automation)):
    (OUT / f"{name}.svg").write_text(draw())
    print(f"docs/diagrams/{name}.svg")
