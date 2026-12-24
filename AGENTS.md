# AGENTS.md

`tfc-devenman` (development environment manager) is a Linux desktop app plus CLI
that sets up and manages a developer's environment for the TecnicoFuelCell
autonomous-systems repositories: folder layout, SSH clones, Docker image and
containers, shell shortcuts and desktop launchers, with all preferences saved
and editable later. Its display name is "Autonomous Environment Manager"
(`APP_NAME` in `src/tfc_devenman/__init__.py`); "TFC Autonomous Systems" is the
department, not the app.

Read [docs/design.md](docs/design.md) before making changes. It records the
agreed design and the reasons behind it. Update it when a design decision
changes.

## Status

Design and visual direction approved (see "Visual direction" in the design
doc and `design/design-brief.json`). Core and the `tfc` CLI are implemented
(`src/tfc_devenman/`, tests in `tests/`). The compose split is committed on local
branch `main` of `autonomous-systems-docker` (staged for the user's review,
not pushed): `Dockerfile.x86` / `Dockerfile.arm`, `compose.x86.yaml` /
`compose.arm.yaml`. The GUI (`src/tfc_devenman/gui/`) has
the start screen, wizard, Review & apply with build view, and management pages.
See "Not done yet" in the design doc for the remaining work.

## Code map

- `config.py`: defaults + user changes (`diff`/`deep_merge`), `${name}`
  resolution, validation (`Issue`), import/export.
- `catalog.py` / `errors.py`: repo catalog and friendly-error catalog (data in
  `data/*.json`).
- `plan.py`: `Op`, `build_plan`, `apply` (stops at first failure; dependents
  blocked; planning is idempotent so retry = plan + apply again). `apply`
  holds the run lock (`runlock.py`), journals the task in progress in
  state.json and cleans up an interrupted run first (`recover_interrupted`,
  `check_interrupted` at startup).
- `modules/`: `folders`, `repos`, `docker`, `shell`, `desktop` (plan/apply),
  `checks` (system check).
- `compose.py`: override rendering and compose commands; `enter.py`: tfc enter.
- `runner.py`: all external commands go through `Runner`; tests use
  `FakeRunner`.
- `activity.py`: run history (`~/.local/state/tfc-devenman/logs/*.json`).
- `entry.py`: entry of the downloaded bundle (`tfc-devenman` = app,
  `tfc-devenman cli ...` = CLI). `install.py`: install/uninstall the bundle for the
  user and the `tfc` command path generated launchers use. `update.py`: check
  GitHub releases, download, verify (SHA256SUMS) and install a newer version. Packaging lives in
  `packaging/` (PyInstaller spec, `build.sh`, `install.sh`); releases in
  `.github/workflows/release.yml`. See "Packaging" in the design doc.
- `gui/`: `main.py` (entry, `--demo`), `window.py` (title bar, text size
  flyout, theme, routing), `model.py` (`SetupModel`: edits, validation,
  pending changes, drafts, prefs), `workers.py` (background threads ->
  Qt signals), `widgets.py` (shared building blocks), `theme.py`, `icons.py`,
  `demo.py` (`DemoRunner`), `pages/` (`start`, `wizard`, `forms`, `review`,
  `manage`).
- Run tests: `.venv\Scripts\python -m pytest` (Windows) or
  `.venv/bin/python -m pytest`. GUI screenshots:
  `.venv\Scripts\python ..\tfc-devenman-tools\gui_snapshots.py` (`--run-states`
  for the running/result/interrupted states; compare with
  `design/direction/` mockups after any visual change).
- Keep auxiliary scripts (screenshots, icon/mockup rendering, one-off helpers)
  out of the repo, in `../tfc-devenman-tools/`.

## Key decisions

- Single user, no root. Everything lives in the user's home (XDG paths).
- `platform` is the CPU architecture: `x86` or `arm` (old `desktop`/`jetson`
  values are mapped). The docker repo is cloned on `main` for both.
- Target: Ubuntu 24.04 with an NVIDIA GPU, x86_64 PCs or arm64 (Jetson, other)
  (JetPack 7+).
- The JSON config is the only source of truth. No configuration through
  environment variables; the app writes fully resolved compose overrides.
- One container per user. Container paths are fixed (`/workspace`,
  `/data/...`); host paths are configurable. `tfc enter <repo-id>` enters a
  repo's ROS workspace; no argument uses the configured default (`vehicle`).
- Repositories are data: the catalog `src/tfc_devenman/data/repos.json` holds
  ids, URLs, branches, folders and workspace paths. Never hardcode repo
  details in code; the user config can override entries or add repos.
- Existing clones in the repositories folder are detected by remote URL and
  used as they are (`clones.py`); containers not created by tfc-devenman are
  flagged. The image is built locally (no registry pull yet).
- `autonomous-systems-docker` has a single `main` branch (`Dockerfile.x86`,
  `Dockerfile.arm`, compose overlays per architecture); `jetson` and `desktop`
  are frozen.
- Config stores only values that differ from the recommended defaults; a
  `null` value removes a recommended key (e.g. a folder the user removed).
- Every change is planned, shown in Review, then applied. Anything the app
  creates is recorded so it can be removed when a feature is turned off.
- One apply at a time (app and CLI), visible on every page, and each task is
  all-or-nothing (clone to a hidden temp folder then rename, atomic file
  writes). See "One apply at a time" in the design doc.
- Errors follow one system (see "Error feedback" in the design doc): same
  icons/colors per severity, feedback closest to the cause, one run-level
  Retry. Friendly messages come from the data catalog
  `src/tfc_devenman/data/errors.json`, shared by the GUI and the CLI.
- Core and the `tfc` CLI use only the Python standard library (no Qt). The GUI
  uses PySide6 + FluentQt. Users get one PyInstaller bundle per architecture
  (no system Python); never hardcode `sys.executable -m tfc_devenman` in generated
  files, use `install.tfc_command(paths)` / `ctx.tfc_command`.
- CLI command name is `tfc`; app/package name is `tfc-devenman`.

## Workspace layout

This folder sits next to the related repos in the parent workspace:

- `../autonomous-systems-docker` (branch `main` with `Dockerfile.x86` /
  `Dockerfile.arm`; the `jetson` wrapper and legacy `jetson-setup/`)
- `../autonomous-systems-vehicle`, `../autonomous-systems-core`,
  `../autonomous-systems-io`, `../autonomous-systems-simulation`
- `../Fluent-Qt` (FluentQt source; agent skill at
  `../Fluent-Qt/.agents/skills/build-fluentqt-gui/SKILL.md`, component catalog
  query script in its `scripts/`, Python API list in
  `../Fluent-Qt/bindings/pyside6/api-manifest.json`)
- `../tfc-devenman-tools` (not in git: `gui_snapshots.py` screenshots in demo
  mode, `render_icon.py` for `data/tfc-devenman.png`, `render_concepts.py` /
  `render_direction.py` for the design mockups; they write into this repo)
- `../branding` (TFC logos: `autonomous-systems-logo*.svg` with the wordmark;
  `autonomous-systems-icon*.svg/png` and `-mark*.svg` without it, centered for
  icons. The app paints the same framing in `gui/widgets.py` `paint_mark`.)

## GUI work

Follow the FluentQt skill for any GUI work. The visual direction is approved;
`implementation_spec` in `design/design-brief.json` is the contract, and the
mockups in `design/concepts/` are the comparison targets. Use only FluentQt
public Python APIs, theme tokens and the bundled Fluent UI System Icons (look
them up by name, e.g. `ic_fluent_cube_20_regular`; `terminal` does not exist,
use `window_console`). `fluentqt.ProgressBar` has a fixed default bar width
(220 px); call `setBarWidth()` on resize to fill the layout.

## Development machine

The maintainer develops on Windows, while the app targets Linux.

- Do not install system software on the Windows machine.
- A Python virtual environment is fine for trying the GUI library, e.g.
  `py -3.13 -m venv .venv` then `.venv\Scripts\pip install FluentQt`.
- Linux-only behavior (Docker, X11, `.desktop` files, `~/.bashrc`) must be
  written to be testable without a Linux machine where possible (pure planning
  functions, injectable paths and command runners). Real verification happens on
  Linux and in CI.
