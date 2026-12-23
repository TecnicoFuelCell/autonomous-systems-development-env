#!/usr/bin/env bash
# Install tfc-devenman for the current user (no root, no Python needed):
#   curl -fsSL https://github.com/TecnicoFuelCell/autonomous-systems-environment-manager/releases/latest/download/install.sh | bash
# A specific version:
#   curl -fsSL .../install.sh | bash -s -- --version v0.2.0
set -euo pipefail

REPO="TecnicoFuelCell/autonomous-systems-environment-manager"

fail() { echo "tfc-devenman: $*" >&2; exit 1; }

version=""
while [ $# -gt 0 ]; do
  case "$1" in
    --version) [ $# -ge 2 ] || fail "--version needs a value, e.g. v0.2.0"; version="$2"; shift 2 ;;
    -h | --help) echo "Usage: install.sh [--version vX.Y.Z]  (default: the latest release)"; exit 0 ;;
    *) fail "unknown option: $1" ;;
  esac
done

[ "$(uname -s)" = Linux ] || fail "tfc-devenman runs on Linux (Ubuntu 24.04 or JetPack 7)."
case "$(uname -m)" in
  x86_64 | amd64) arch=x86_64 ;;
  aarch64 | arm64) arch=aarch64 ;;
  *) fail "unsupported CPU $(uname -m); x86_64 and arm64 are supported." ;;
esac

glibc="$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}')"
if [ -n "$glibc" ] && [ "$(printf '%s\n2.39\n' "$glibc" | sort -V | head -n1)" != 2.39 ]; then
  fail "needs Ubuntu 24.04 or newer (or JetPack 7); this system has glibc $glibc."
fi

if [ -n "$version" ]; then
  base="https://github.com/$REPO/releases/download/$version"
else
  base="https://github.com/$REPO/releases/latest/download"
fi
archive="tfc-devenman-linux-$arch.tar.gz"

download() {
  if command -v curl >/dev/null; then
    curl -fL --progress-bar -o "$2" "$1"
  elif command -v wget >/dev/null; then
    wget -q --show-progress -O "$2" "$1"
  else
    fail "install curl or wget first."
  fi
}

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "Downloading $archive${version:+ ($version)}"
download "$base/$archive" "$tmp/$archive" || fail "could not download $base/$archive"
download "$base/SHA256SUMS" "$tmp/SHA256SUMS" || fail "could not download the checksums"
(cd "$tmp" && grep " $archive\$" SHA256SUMS | sha256sum -c --quiet -) \
  || fail "the download is damaged (checksum mismatch). Run the command again."

tar -xzf "$tmp/$archive" -C "$tmp"
"$tmp/tfc-devenman/tfc-devenman" cli install-app
