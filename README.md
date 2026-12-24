# Development environment manager

**Autonomous Environment Manager** (`tfc-devenman`, command `tfc`): development environment installer and manager for the autonomous-systems repositories, for Linux machines with an NVIDIA GPU: x86_64 PCs or arm64 machines (Jetson with JetPack 7+ and other NVIDIA arm64 systems).

It sets up a folder layout, clones the repositories over SSH, builds the Docker image, creates the container and adds terminal and desktop shortcuts. Every choice is saved and can be changed later in the app or with the `tfc` command.

Design: [docs/design.md](docs/design.md).

## Requirements

- Ubuntu 24.04 (or JetPack 7+ on Jetson) on x86_64 or arm64, with an NVIDIA GPU
- Docker and the NVIDIA Container Toolkit, with Docker set up to use it (JetPack
  does this; on PCs run it once, or let the app do it from the system check):
  `sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker`
- SSH access to the TecnicoFuelCell `autonomous-systems-*` repositories on GitHub

## Install

No Python or root needed:

```bash
curl -fsSL https://github.com/TecnicoFuelCell/autonomous-systems-environment-manager/releases/latest/download/install.sh | bash
```

Or download `tfc-devenman-linux-x86_64.tar.gz` (PCs) or
`tfc-devenman-linux-aarch64.tar.gz` (Jetson, arm64) from the
[releases](https://github.com/TecnicoFuelCell/autonomous-systems-environment-manager/releases),
extract it and run `tfc-devenman/tfc-devenman`; the app offers to install itself.
Either way it lands in `~/.local/share/tfc-devenman`, with an app-menu entry and
`tfc-devenman` in `~/.local/bin`. Remove it with `tfc uninstall-app` or from
Settings (your settings, repositories and container stay).

The app checks for new versions and installs them from Settings › About (or
`tfc update`).

## Releasing

Set `__version__` in `src/tfc_devenman/__init__.py`, commit, then push a matching
tag (`git tag v0.1.0 && git push origin v0.1.0`). The Release workflow builds
both architectures, tests the bundles and publishes them. Build locally on
Linux with `packaging/build.sh`.

## Desktop app from source

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[gui]"
.venv/bin/tfc-devenman                    # the app
.venv/bin/tfc-devenman --demo             # simulated machine in a throwaway home folder
.venv/bin/tfc-devenman --demo --demo-fail build   # also: clone, ssh, docker, nvidia
.venv/bin/tfc-devenman --demo --demo-existing     # vehicle and core already cloned
```

Demo mode runs anywhere (also Windows/macOS) and never touches your real
home folder, Docker or git.

## Command line

With the installed app, `tfc` is available once Shortcuts are applied
(otherwise run `tfc-devenman cli <command>`). From source:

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
```

Helper scripts (screenshots, icon and mockup rendering) are kept outside the
repository.
