#!/bin/bash
# Installs the pinned gitleaks and checks its checksum. Used by the workflow
# "Secrets" and on a development machine.
# Usage: scripts/install-gitleaks.sh [<directory>]    (default ~/.local/bin)
set -euo pipefail
VERSION=8.30.1
SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
target=${1:-$HOME/.local/bin}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL -o "$tmp/gitleaks.tar.gz" \
    "https://github.com/gitleaks/gitleaks/releases/download/v$VERSION/gitleaks_${VERSION}_linux_x64.tar.gz"
echo "$SHA256  $tmp/gitleaks.tar.gz" | sha256sum --check --quiet
tar -xzf "$tmp/gitleaks.tar.gz" -C "$tmp" gitleaks
install -D -m 755 "$tmp/gitleaks" "$target/gitleaks"
echo "gitleaks $VERSION installed in $target"
