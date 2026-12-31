#!/usr/bin/env python3
"""Build the documentation website from the Markdown files of this repository.

    pip install -r website/requirements.txt
    python3 website/build.py            writes website/_build/site

The files stay written for GitHub. This script copies the pages named in
mkdocs.yml, translates what MkDocs writes differently (notes, lists) and points
links to all other files at GitHub.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys

import yaml

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
BUILD = HERE / "_build"
PAGES = BUILD / "pages"
GITHUB = "https://github.com/luckynrslevin/home-server"
BRAND = REPO / "roles/platform/dashboard/files/brand"
KINDS = {"NOTE": "note", "TIP": "tip", "IMPORTANT": "warning", "WARNING": "warning", "CAUTION": "danger"}
LIST = re.compile(r"\s*(?:[-*]|\d+\.)\s")


def pages(nav):
    for entry in nav:
        for value in entry.values() if isinstance(entry, dict) else [entry]:
            yield from pages(value) if isinstance(value, list) else [value]


def link(target, page, known):
    """A link from one page: kept for pages and pictures of the site, else to GitHub."""
    path, mark, anchor = target.partition("#")
    if not path or re.match(r"[a-z]+:", path):
        return target
    found = os.path.normpath(os.path.join(os.path.dirname(page), path))
    if found == "README.md":
        found = "index.md"
    here = os.path.dirname("" if page == "README.md" else page)
    if found in known:
        return os.path.relpath(found, here or ".") + mark + anchor
    source = REPO / found
    if not source.exists():
        sys.exit(f"{page}: dead link {target}")
    if source.suffix in (".svg", ".png", ".jpg"):
        copy = PAGES / found
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, copy)
        return os.path.relpath(found, here or ".")
    return f"{GITHUB}/{'tree' if source.is_dir() else 'blob'}/main/{found}{mark}{anchor}"


def indent(line):
    return len(line) - len(line.lstrip())


def translate(text, page, known):
    out, code, note, before = [], False, False, ""
    for line in text.split("\n"):
        if line.lstrip("> ").startswith("```"):
            code = not code
        if not code:
            start = re.match(r"> \[!(\w+)\]\s*$", line)
            if start:
                note = True
                out += ["", f"!!! {KINDS[start.group(1)]}", ""]
                before = ""
                continue
            line = re.sub(r"(\]\()([^)\s]+)(\))", lambda m: m[1] + link(m[2], page, known) + m[3], line)
            line = re.sub(r'((?:src|href)=")([^"]+)(")', lambda m: m[1] + link(m[2], page, known) + m[3], line)
        if note:
            if line.startswith(">"):
                line = "    " + line[1:].removeprefix(" ")
            else:
                note = False
                out.append("")
        # GitHub starts a list right after a line of text, MkDocs does not.
        # Text indented further than the list belongs to the item above.
        if not code and LIST.match(line) and before.strip() and not LIST.match(before) and indent(line) >= indent(before):
            out.append("")
        out.append(line)
        before = line
    return "\n".join(out)


def main():
    config = yaml.load((HERE / "mkdocs.yml").read_text(), Loader=yaml.BaseLoader)
    known = set(pages(config["nav"]))
    shutil.rmtree(BUILD, ignore_errors=True)
    for page in sorted(known):
        source = "README.md" if page == "index.md" else page
        target = PAGES / page
        target.parent.mkdir(parents=True, exist_ok=True)
        text = (REPO / source).read_text()
        # The badges come from other servers; the website loads nothing from there.
        text = re.sub(r"<p>\n(?:<a .*shields\.io.*\n|<a .*badge\.svg.*\n)+</p>\n", "", text)
        target.write_text(translate(text, source, known))
    look = PAGES / "look"
    look.mkdir()
    for name in ("icon.svg", "figtree.woff2", "figtree-OFL.txt"):
        shutil.copy(BRAND / name, look)
    shutil.copy(HERE / "look.css", look)
    subprocess.run([sys.executable, "-m", "mkdocs", "build", "--strict", "-q", "-f", str(HERE / "mkdocs.yml")], check=True)
    print(f"{len(known)} pages in {BUILD / 'site'}")


if __name__ == "__main__":
    main()
