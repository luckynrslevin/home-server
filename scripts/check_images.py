#!/usr/bin/env python3
"""Look for newer container images than those in roles/*/*/defaults/main.yml.

    python3 scripts/check_images.py            print the findings
    python3 scripts/check_images.py --issue    also keep them in a GitHub issue

Fixes within the version named in a tag arrive on their own (AutoUpdate);
this is about the rest, which somebody has to decide:
  - a newer version of the same kind of tag: 3.6 -> 3.7, v3 -> v4
  - containers that belong to an app (COMPANIONS): compared with the compose
    file of that app, because the newest version may not be supported
A source that cannot be read is an error, not "nothing new".
Standard library only. Runs daily in .github/workflows/image-check.yml.
"""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL = "container-updates"
TITLE = "Newer container images available"
# Variables that are not checked, and why.
SKIP = {
    "pihole_image": "replaced by technitium",
    "pihole_unbound_image": "replaced by technitium",
    "caddy_image": "built by this project, its other tags are run numbers",
    "immich_ml_image": "same version as immich_server_image",
}
IMMICH = "https://github.com/immich-app/immich/releases/download/{tag}/docker-compose.yml"
PAPERLESS = ("https://raw.githubusercontent.com/paperless-ngx/paperless-ngx/v{tag}"
             "/docker/compose/docker-compose.postgres-tika.yml")
# variable: (variable of the app, its compose file, image there, exact).
# exact: the whole reference must be the same; otherwise only the major version.
COMPANIONS = {
    "immich_postgres_image": ("immich_server_image", IMMICH, "postgres", True),
    "immich_valkey_image": ("immich_server_image", IMMICH, "valkey", True),
    "paperless_postgres_image": ("paperless_app_image", PAPERLESS, "postgres", False),
    "paperless_redis_image": ("paperless_app_image", PAPERLESS, "valkey", False),
    "paperless_gotenberg_image": ("paperless_app_image", PAPERLESS, "gotenberg", False),
}


def fetch(url, headers=None):
    """Body and headers. Registries limit the rate, so try again."""
    for attempt in range(5):
        request = urllib.request.Request(url, headers={"User-Agent": "image-check", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.read().decode(), answer.headers
        except urllib.error.HTTPError as error:
            if (error.code != 429 and error.code < 500) or attempt == 4:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
        time.sleep(3 * 2 ** attempt)


def registry_tags(repository):
    """All tags of an image such as ghcr.io/authelia/authelia."""
    host, name = repository.split("/", 1)
    host = {"docker.io": "registry-1.docker.io"}.get(host, host)
    url, headers, tags = f"https://{host}/v2/{name}/tags/list?n=1000", {}, []
    for _ in range(200):
        try:
            body, answer = fetch(url, headers)
        except urllib.error.HTTPError as error:
            if error.code != 401 or headers:
                raise
            where = dict(re.findall(r'(\w+)="([^"]*)"', error.headers["WWW-Authenticate"]))
            query = urllib.parse.urlencode({"service": where.get("service", ""), "scope": f"repository:{name}:pull"})
            token = json.loads(fetch(f"{where['realm']}?{query}")[0])
            headers = {"Authorization": "Bearer " + (token.get("token") or token["access_token"])}
            continue
        tags += json.loads(body)["tags"] or []
        following = re.search(r'<([^>]+)>;\s*rel="?next', answer.get("Link") or "")
        if not following:
            return tags
        url = urllib.parse.urljoin(url, following[1])
    raise RuntimeError(f"{repository}: too many pages of tags")


def read_images(root=ROOT):
    """{variable: image} of all roles."""
    images = {}
    for path in sorted(glob.glob(os.path.join(root, "roles/*/*/defaults/main.yml"))):
        with open(path) as handle:
            values = dict(re.findall(r'^(\w+): "([^"]*)"', handle.read(), re.M))
        for name, value in values.items():
            if name.endswith("_image"):
                images[name] = re.sub(r"\{\{ (\w+) \}\}", lambda m, v=values: v[m[1]], value)
    return images


def split(image):
    """(repository, tag) without a digest."""
    repository, tag = image.split("@")[0].rsplit(":", 1)
    return repository, tag


def version(tag):
    """'v3' -> ('v', (3,), ''), '7-alpine' -> ('', (7,), '-alpine'), 'latest' -> None"""
    match = re.fullmatch(r"(v?)(\d+(?:\.\d+)*)((?:-[a-z]+)?)", tag)
    return match and (match[1], tuple(int(n) for n in match[2].split(".")), match[3])


def newest(tag, tags):
    """Highest tag written like `tag`: same prefix, suffix and number of parts."""
    prefix, numbers, suffix = version(tag)
    alike = [(v[1], t) for t in tags if (v := version(t))
             and (v[0], len(v[1]), v[2]) == (prefix, len(numbers), suffix)]
    if (numbers, tag) not in alike:
        raise RuntimeError(f"the tag {tag} does not exist (any more)")
    return max(alike)[1]


def newest_within(tag, tags):
    """Highest complete version the tag stands for: v3 -> v3.4.3"""
    prefix, numbers, _ = version(tag)
    inside = [(v[1], t) for t in tags if (v := version(t)) and v[0] == prefix and not v[2]
              and len(v[1]) == 3 and v[1][:len(numbers)] == numbers]
    if not inside:
        raise RuntimeError(f"no complete version for the tag {tag}")
    return max(inside)[1]


def major(tag):
    match = re.match(r"v?(\d+)", tag)
    if not match:
        raise RuntimeError(f"no version in the tag {tag}")
    return int(match[1])


def compose_image(text, name):
    """The image called `name` (last part of its path) in a compose file."""
    found = {image for image in re.findall(r"^\s*image:\s*['\"]?([\w./:@-]+)", text, re.M)
             if ":" in image and split(image)[0].rsplit("/", 1)[-1] == name}
    if len(found) != 1:
        raise RuntimeError(f"expected one image {name} in the compose file, found {len(found)}")
    return found.pop()


def check(images, tags_of=registry_tags, read=lambda url: fetch(url)[0]):
    """(findings, errors, notes): lists of (variable, ours, theirs, reason) and of texts."""
    findings, errors, notes, tags, files = [], [], [], {}, {}

    def cached(store, key, load):
        if key not in store:
            store[key] = load(key)
        return store[key]

    for name in COMPANIONS:
        if name not in images:
            errors.append(f"{name}: not in the roles, adjust COMPANIONS")
    for name, image in images.items():
        try:
            repository, tag = split(image)
            if name in SKIP:
                notes.append(f"{name}: not checked, {SKIP[name]}")
            elif name in COMPANIONS:
                app, url, wanted, exact = COMPANIONS[name]
                app_repository, app_tag = split(images[app])
                release = newest_within(app_tag, cached(tags, app_repository, tags_of))
                theirs = compose_image(cached(files, url.format(tag=release), read), wanted)
                same = image == theirs if exact else (
                    repository.rsplit("/", 1)[-1] == wanted and major(tag) == major(split(theirs)[1]))
                if not same:
                    findings.append((name, image, theirs, f"used by {app_repository.rsplit('/', 1)[-1]} {release}"))
            elif not version(tag):
                notes.append(f"{name}: not checked, the tag {tag} names no version")
            else:
                latest = newest(tag, cached(tags, repository, tags_of))
                if latest != tag:
                    findings.append((name, image, f"{repository}:{latest}", "newer version"))
        except Exception as error:  # report all sources, not only the first broken one
            errors.append(f"{name}: {type(error).__name__}: {error}")
    return findings, errors, notes


def render(findings):
    """Text of the issue. The mark in it recognises the same findings the next day."""
    rows = "\n".join(f"| `{n}` | `{ours}` | `{theirs}` | {reason} |" for n, ours, theirs, reason in findings)
    mark = hashlib.sha256(json.dumps(sorted(findings)).encode()).hexdigest()[:16]
    return f"""The daily check found images that do not arrive through auto-update:

| Variable | Ours | Upstream | |
|---|---|---|---|
{rows}

Before changing one: read the release notes, and run the full test. A new major version of a database needs its own plan, because the new version does not start with the old data.

This issue is updated by `scripts/check_images.py`. Close it to leave the versions as they are: a new one is opened only when the findings change.

<!-- findings:{mark} -->
"""


def plan(body, latest):
    """What to do with the newest issue: None, 'create', 'edit' or 'close'."""
    if not body:
        return "close" if latest and latest["state"] == "OPEN" else None
    if not latest:
        return "create"
    mark = re.search(r"<!-- findings:\w+ -->", body)[0]
    if mark in latest["body"]:
        return None
    return "edit" if latest["state"] == "OPEN" else "create"


def gh(*arguments, text=None):
    return subprocess.run(["gh", *arguments], input=text, check=True, stdout=subprocess.PIPE, text=True).stdout


def update_issue(findings):
    issues = json.loads(gh("issue", "list", "--label", LABEL, "--state", "all", "--limit", "1",
                           "--json", "number,state,body"))
    latest = issues[0] if issues else None
    body = render(findings) if findings else None
    action = plan(body, latest)
    if action == "create":
        gh("label", "create", LABEL, "--force", "--color", "0e8a16", "--description", "Found by the daily image check")
        gh("issue", "create", "--title", TITLE, "--label", LABEL, "--body-file", "-", text=body)
    elif action == "edit":
        gh("issue", "edit", str(latest["number"]), "--body-file", "-", text=body)
        gh("issue", "comment", str(latest["number"]), "--body", "The findings have changed, see the table above.")
    elif action == "close":
        gh("issue", "close", str(latest["number"]), "--comment", "Nothing left to update.")
    print(f"Issue: {action or 'nothing to do'}")


def main():
    findings, errors, notes = check(read_images())
    for name, ours, theirs, reason in findings:
        print(f"UPDATE {name}: {ours} -> {theirs} ({reason})")
    for line in notes:
        print(f"note   {line}")
    for line in errors:
        print(f"ERROR  {line}", file=sys.stderr)
    if errors:
        sys.exit("Not all sources could be checked; the issue stays as it is.")
    print(f"{len(findings)} finding(s)")
    if "--issue" in sys.argv[1:]:
        update_issue(findings)


if __name__ == "__main__":
    main()
