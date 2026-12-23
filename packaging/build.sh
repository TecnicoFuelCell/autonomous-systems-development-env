#!/usr/bin/env bash
# Build the downloadable app on Linux (Ubuntu 24.04 / JetPack 7):
#   packaging/build.sh   ->   dist/tfc-devenman-linux-<arch>.tar.gz
# Needs python3-venv and the X11 libraries bundled for Qt:
#   sudo apt install python3-venv libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
#     libxcb-keysyms1 libxcb-render-util0 libxkbcommon-x11-0
set -euo pipefail
cd "$(dirname "$0")/.."

case "$(uname -m)" in
  x86_64 | amd64) arch=x86_64 ;;
  aarch64 | arm64) arch=aarch64 ;;
  *) echo "Unsupported CPU: $(uname -m)" >&2; exit 1 ;;
esac

python3 -m venv build/venv
build/venv/bin/pip install --quiet --upgrade pip
build/venv/bin/pip install --quiet ".[gui,bundle]"
build/venv/bin/pyinstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/tfc-devenman.spec

dist/tfc-devenman/tfc-devenman cli --version
QT_QPA_PLATFORM=offscreen dist/tfc-devenman/tfc-devenman --smoke-test

archive="dist/tfc-devenman-linux-$arch.tar.gz"
tar -C dist -czf "$archive" tfc-devenman
echo "Built $archive. Try it: dist/tfc-devenman/tfc-devenman"
