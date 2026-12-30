#!/usr/bin/env python3
"""Checks for scripts/check_images.py, without network.

    python3 scripts/test_check_images.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_images as c  # noqa: E402

# --- Tags: only the same kind of tag counts ---
TAGS = ["3.5", "3.6", "3.6.3", "3.7", "3.7.1", "3.10", "4", "latest", "v9", "3.11-beta", "20261230", "commit-99"]
assert c.newest("3.6", TAGS) == "3.10", "numbers, not text"
assert c.newest("3.10", TAGS) == "3.10"
assert c.newest("v3", ["v3", "v3.4.3", "v4", "5", "v4-rc"]) == "v4"
assert c.newest("7-alpine", ["7-alpine", "8", "8-alpine", "9-trixie"]) == "8-alpine"
assert c.newest_within("v3", ["v3", "v3.4.3", "v3.10.0", "v4.0.1", "v30.0.0"]) == "v3.10.0"
assert c.newest_within("3.6", ["3.6.3", "3.7.1", "3.60.1"]) == "3.6.3"
assert c.version("latest") is None
for broken in (lambda: c.newest("2", TAGS), lambda: c.newest_within("9", TAGS)):
    try:
        broken()
    except RuntimeError:
        continue
    raise AssertionError("a tag that is gone must be an error")

# --- The roles: every image is readable, and either checked or skipped on purpose ---
images = c.read_images()
assert images["immich_server_image"].endswith(":v3") or "{{" not in images["immich_server_image"]
assert not [i for i in images.values() if "{{" in i], images
assert set(c.SKIP) | set(c.COMPANIONS) <= set(images), "names in check_images.py that no role has"

# --- Findings ---
IMMICH = """
    image: ghcr.io/immich-app/immich-server:${IMMICH_VERSION:-release}
    image: docker.io/valkey/valkey:9@sha256:aaa
    image: ghcr.io/immich-app/postgres:14-x@sha256:bbb
"""
PAPERLESS = """
    image: docker.io/valkey/valkey:9-alpine
    image: docker.io/library/postgres:18
    image: ghcr.io/paperless-ngx/paperless-ngx:latest
    image: docker.io/gotenberg/gotenberg:8.38
"""
OURS = {
    "immich_server_image": "ghcr.io/immich-app/immich-server:v3",
    "immich_postgres_image": "ghcr.io/immich-app/postgres:14-x@sha256:bbb",
    "immich_valkey_image": "docker.io/valkey/valkey:9@sha256:old",
    "paperless_app_image": "ghcr.io/paperless-ngx/paperless-ngx:3.6",
    "paperless_postgres_image": "example.org/postgres:18-trixie",
    "paperless_redis_image": "example.org/redis:7-alpine",
    "paperless_gotenberg_image": "docker.io/gotenberg/gotenberg:8",
    "caddy_image": "example.org/caddy:2",
    "sftp_image": "example.org/sftp:latest",
}
REGISTRY = {"ghcr.io/immich-app/immich-server": ["v3", "v3.4.3", "v4", "v4.0.1"],
            "ghcr.io/paperless-ngx/paperless-ngx": ["3.6", "3.6.3"]}
asked = []


def read(url):
    asked.append(url)
    return IMMICH if "immich" in url else PAPERLESS


findings, errors, notes = c.check(OURS, REGISTRY.__getitem__, read)
assert not errors, errors
assert {f[0]: f[2] for f in findings} == {
    "immich_server_image": "ghcr.io/immich-app/immich-server:v4",
    "immich_valkey_image": "docker.io/valkey/valkey:9@sha256:aaa",
    "paperless_redis_image": "docker.io/valkey/valkey:9-alpine"}, findings
assert len(asked) == 2 and any("/v3.4.3/" in url for url in asked), "compose file of our major version, read once"
assert len(notes) == 2 and "run numbers" in notes[0] + notes[1], notes


def down(_):
    raise OSError("down")


assert len(c.check(OURS, down, read)[1]) == 7, "sources that cannot be read are errors"
assert c.check(OURS, REGISTRY.__getitem__, lambda url: "image: nothing:1")[1], "a changed compose file is an error"

# --- The issue ---
body, other = c.render(findings), c.render(findings[:1])
assert c.render(findings[::-1]).splitlines()[-1] == body.splitlines()[-1], "the order does not matter"
for new, latest, action in (
        (None, None, None), (body, None, "create"),
        (body, {"state": "OPEN", "body": body}, None), (other, {"state": "OPEN", "body": body}, "edit"),
        (None, {"state": "OPEN", "body": body}, "close"), (None, {"state": "CLOSED", "body": body}, None),
        (body, {"state": "CLOSED", "body": body}, None), (other, {"state": "CLOSED", "body": body}, "create")):
    assert c.plan(new, latest) == action, (action, latest)
print("OK: image check")
