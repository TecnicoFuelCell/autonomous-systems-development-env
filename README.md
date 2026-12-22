# tfc-asdev

Development environment installer and manager for the TecnicoFuelCell
autonomous-systems repositories, for Linux machines with an NVIDIA GPU: x86_64
PCs or arm64 machines (Jetson with JetPack 7+ and other NVIDIA arm64 systems).

It sets up a folder layout, clones the repositories over SSH, builds the Docker
image, creates the container and adds terminal and desktop shortcuts. Every
choice is saved and can be changed later with the `tfc` command (and soon the
GUI).

Status: core, `tfc` command and the desktop app (first-run wizard and
management pages) implemented; packaging not done yet. Design:
[docs/design.md](docs/design.md).

## Requirements

- Ubuntu 24.04 (or JetPack 7+ on Jetson) on x86_64 or arm64, with an NVIDIA GPU
- Docker and the NVIDIA Container Toolkit
- SSH access to the TecnicoFuelCell `autonomous-systems-*` repositories on GitHub

## Desktop app

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[gui]"
.venv/bin/tfc-asdev                    # the app
.venv/bin/tfc-asdev --demo             # simulated machine in a throwaway home folder
.venv/bin/tfc-asdev --demo --demo-fail build   # also: clone, ssh, docker
.venv/bin/tfc-asdev --demo --demo-existing     # vehicle and core already cloned
```

Demo mode runs anywhere (also Windows/macOS) and never touches your real
home folder, Docker or git.

## Command line

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/tfc doctor          # check Docker, the NVIDIA toolkit, git and SSH access
.venv/bin/tfc plan            # what would change
.venv/bin/tfc apply           # do it
tfc enter                     # shell in the container (default: vehicle)
tfc enter simulation          # shell in the simulation workspace
```

Settings:

```bash
tfc config show               # your changes from the recommended settings
tfc config set container.default_enter simulation
tfc config reset container.default_enter
tfc config export mine.tfc.json
tfc config import mine.tfc.json
```

## Development

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev,gui]"   # Windows: .venv\Scripts\pip
.venv/bin/python -m pytest
.venv/bin/python tools/gui_snapshots.py [--theme dark] [--fail build] [--scale 1.3]
```

`tools/gui_snapshots.py` drives the app in demo mode through every main screen
and saves screenshots to `design/app/` (it also fails on any error).
