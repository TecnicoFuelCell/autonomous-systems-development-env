# tfc-devenman design

Development environment installer and manager for the TecnicoFuelCell
autonomous-systems repositories, for individual users on Linux machines with an
NVIDIA GPU: x86_64 PCs, or arm64 machines (Jetson with JetPack 7+ and other
NVIDIA arm64 systems).

Status: design and visual direction approved; core, `tfc` CLI and GUI
implemented; compose split done on local branches in
`autonomous-systems-docker`. Not tested on real Linux/Docker yet.

### Known library issue

FluentQt's Linux client-side frame (`src/components/windowing/WindowChromeFrame.cpp`)
sets the resize cursor on the whole window from its edge hit zones and relies on
Leave events to reset it; on X11/Wayland these can be missed, so the cursor stays
a resize arrow. tfc-devenman sets an explicit arrow cursor on the title bar and
content as a workaround; the proper fix belongs in FluentQt.

### Not done yet

- First real release: verify the bundle on an Ubuntu 24.04 desktop and a
  JetPack 7 Jetson (X11 and Wayland, app-menu entry, `tfc enter`).
- Dashboard: pull / re-clone actions per repository.
- Narrow windows: collapse the wizard rail and navigation list to icons.
- `Toast` for background events (e.g. the container stops while the app is open).
- Visual evidence review on a real Linux desktop and a Jetson (native title bar,
  fonts, display scaling).

## Visual direction (approved)

Hybrid of three concepts, recorded in `design/design-brief.json` (validator:
PASS). The current target screens are in `design/direction/` (revision 2);
the original concept mockups are in `design/concepts/`. Their render scripts
live outside the repo (`../tfc-devenman-tools/`).

Revision 2 rules (product-owner feedback: too much text, accent too bright):

- One focus per screen. Finished and waiting groups collapse to one row with
  status-icon counts; only the active group is expanded.
- Short names (`vehicle`, `simulation`, "Build image"); paths, branches and
  other details go in tooltips or appear when a row is expanded.
- No step descriptions in the wizard rail; no extra info cards.
- Default Fluent accent (no brand seed). The logo colors appear only in the
  title-bar mark.

Elements of the hybrid:

- **Main frame: pre-flight checklist.** Wizard with a vertical `Stepper` rail on
  the left (becomes the `NavigationView` after setup, same names and icons).
  Review & apply shows one overall progress bar and one card per group; the
  running task shows its progress and a Show output action that opens the
  image build view.
- **Image build view: from the build console concept.** Build heading, "Step k
  of M" caption, a layer strip with one segment per Dockerfile step (reused
  from cache / built / running / waiting), a Follow output switch, copy/save,
  and a large output panel.
- **Docker step and Dashboard container section: from the mount map concept.**
  A "Folders in the container" list: host folder -> fixed container path per
  row; the repositories row expands to list repos. A "tfc enter opens" setting
  picks the default repo.

The `implementation_spec` in the brief is the visual contract for GUI work.

## Goals

- Guide a user step by step through setting up their environment: folder layout,
  cloning the repositories, building the Docker image, creating the container,
  and adding shortcuts.
- Save every preference in a file and allow changing any of them later from the
  app. Every option has a recommended value; customizing one never prevents
  resetting it to the recommendation.
- Replace the `jetson` bash CLI in `autonomous-systems-docker` with a Python
  CLI (`tfc`).
- Single-user setup only. The multi-user/shared-machine provisioning of
  `autonomous-systems-docker/jetson-setup/` (users, groups, sudoers, umask, root
  operation) is out of scope.

## Decisions log

| Topic | Decision |
|---|---|
| Docker repo layout | One `main` branch in `autonomous-systems-docker` with `Dockerfile.x86` and `Dockerfile.arm`; `jetson` and `desktop` branches frozen. ZED/Argus/nvcam leftovers removed. |
| Architecture | `platform` is the CPU architecture: `x86` or `arm` (old values `desktop`/`jetson` still accepted). |
| Image source | Build locally only for the first version. Pulling a prebuilt image from a registry may come later. |
| Existing clones / containers | Clones already in the repositories folder are detected by their remote URL (even under another folder name, which is then adopted) and used as they are: never cloned again, branch never switched. A folder holding a different repository is reported. Containers not created by tfc-devenman are flagged and replaced only through Review & apply. |
| Visual design | Three full-window concepts and a user choice before building the real UI. |
| Testing | Automated tests in GitHub Actions on Linux; the user tests manually on a Linux desktop and a Jetson. No system installs on the Windows dev machine. |
| Containers | Exactly one container per user. |
| Configuration channel | JSON config only, no environment variables. |
| Clone protocol | SSH. |

## Recommended defaults

Every value below can be overridden by the user.

- Root folder: `~/tfc-autonomous`, with `repositories/` and `data/`
  (`data/logs`, `data/rosbags`, `data/models`).
- Branches: `main` for every repository, including the docker repo.
- Container: `tfc-autonomous`; image `tfc-ros2-jazzy:<x86|arm>`.
- Mounts: `repositories/` at `/workspace`, `data/*` at `/data/*`.
- Default `tfc enter` target: the `vehicle` repo.
- Desktop launcher terminal: `x-terminal-emulator`, falling back to
  `gnome-terminal`.
- Python: core code compatible with Python 3.12 (Ubuntu 24.04 / JetPack 7
  system Python).

## Repository catalog

Repositories are data, not code. The app ships a catalog file
(`src/tfc_devenman/data/repos.json`) that holds the recommended values for each
repo. No module hardcodes repo names, URLs, branches or folders; adding or
removing a repo means editing this file only. The user config can override any
field of a catalog entry, disable an entry, or add extra repos with the same
fields.

Each entry has:

- `id`: short name used everywhere (`vehicle`, `core`, `io`, `simulation`,
  `docker`). This is the name for `tfc enter <id>`.
- `name`: display name.
- `url`: SSH clone URL.
- `branch`: default branch, either one value or per architecture
  (`{"x86": "...", "arm": "..."}`); today every repo uses `main`.
- `folder`: folder name under the code folder.
- `submodules`: whether to initialize submodules.
- `workspace`: ROS workspace path inside the repo (`.` for vehicle,
  `ros2_ws` for simulation). `tfc enter <id>` starts here.
- `enabled`: cloned by default or not.
- `role` (optional): marks special repos, e.g. `docker` for the repo that
  provides the Dockerfile and compose files, so the image module finds it
  without knowing its name.

```json
{
  "version": 1,
  "repos": [
    {
      "id": "vehicle",
      "name": "Vehicle",
      "url": "git@github.com:TecnicoFuelCell/autonomous-systems-vehicle.git",
      "branch": "main",
      "folder": "autonomous-systems-vehicle",
      "submodules": true,
      "workspace": ".",
      "enabled": true
    },
    {
      "id": "docker",
      "name": "Docker",
      "url": "git@github.com:TecnicoFuelCell/autonomous-systems-docker.git",
      "branch": "main",
      "folder": "autonomous-systems-docker",
      "submodules": false,
      "workspace": ".",
      "enabled": true,
      "role": "docker"
    }
  ]
}
```

All repos are cloned over SSH. Users must have SSH access to them; the app
checks this and tells the user when it fails.

Initial catalog contents:

| Repo | Notes |
|---|---|
| `autonomous-systems-docker` | Runtime environment: `Dockerfile.x86`, `Dockerfile.arm` and compose files, all on `main`. |
| `autonomous-systems-vehicle` | Submodule `core`. ROS workspace at repo root. |
| `autonomous-systems-core` | Submodule `io`. |
| `autonomous-systems-io` | |
| `autonomous-systems-simulation` | Submodule `core` at `ros2_ws/src/core`. ROS workspace at `ros2_ws/`. Its `.gitmodules` lists that submodule twice (names `core` and `ros2_ws/src/core`); should be fixed upstream. |

All five are cloned standalone, and submodules are initialized inside vehicle and
simulation. The standalone `core`/`io` clones are separate checkouts from the
submodule copies, so the UI should make that clear.

## Architecture

One Python package, three layers sharing the same config:

1. **Core** (standard library only, no Qt): config model, recommended defaults,
   path resolution, and feature modules. Each module can inspect the current
   state, plan changes against the config, apply them, and remove what it
   created.
2. **CLI `tfc`**: runs on the system `python3` (no Qt), for fast shell
   shortcuts and desktop launchers.
3. **GUI**: PySide6 + FluentQt (`pip install FluentQt`). Long tasks (git clone,
   docker build) run through `QProcess` so output streams live and can be
   cancelled.

Implementation order: core + `tfc` CLI first (replaces `jetson`, testable
without a GUI), then the GUI on top.

### Feature modules

1. **System check**: Docker installed and running, user in the `docker` group,
   Docker set up for NVIDIA GPUs, git, `ssh -T git@github.com`, `git ls-remote`
   per repo, platform detection. Anything needing sudo is shown as a fix to run,
   not done silently.
   - The container uses `runtime: nvidia` (PCs and Jetsons). Installing the
     NVIDIA Container Toolkit is not enough: Docker lists the `nvidia` runtime
     only after `nvidia-ctk runtime configure --runtime=docker` and a Docker
     restart (JetPack does this; on PCs it is often missed). `--gpus` is no
     alternative: recent Docker implements it through CDI specs, which need
     another root step (`nvidia-ctk cdi generate`).
   - The check reads the runtime names from `docker info` exactly
     (`src/tfc_devenman/nvidia.py`). Toolkit installed but not set up: "Docker is
     not set up for NVIDIA GPUs" with the command and a "Set up Docker for
     NVIDIA" button that runs it through `pkexec` (the system password dialog),
     then checks again. The app itself still never runs as root.
   - Build image and Create container run the same check first, so
     `tfc apply` stops in seconds with the same message instead of after the
     build.
2. **Folders**: create the configured folder layout.
3. **Repositories**: clone with submodules, pick branch, show status, pull.
4. **Docker image**: select the architecture overlay, build the image.
5. **Container**: the single compose project and container.
6. **Shell integration**: `tfc` on PATH via `~/.local/bin`, a marked managed
   block in `~/.bashrc` for aliases. Disabling removes the block.
7. **Desktop launcher**: a `.desktop` file in `~/.local/share/applications`
   (optionally `~/Desktop`) that opens a terminal running `tfc enter`.

Ideas reused from `jetson-setup/setup_jetson.py`: JSON describing the desired
state; named directories that reference each other (`${root}/repositories`);
compute a plan, show it, then apply; `present`/`absent` state so turning a
feature off removes what was created; atomic file writes.

### Architecture detection

- `x86`: `x86_64`; `nvidia-smi` must report a GPU.
- `arm`: `aarch64`. On a Jetson (`/etc/nv_tegra_release` exists, JetPack 7+)
  the GPU check passes without `nvidia-smi`; other arm64 machines need
  `nvidia-smi` to report a GPU.
- The user can override the detected architecture. Old config values
  `desktop`/`jetson` are read as `x86`/`arm`.
- CUDA/JetPack differences only affect the Dockerfiles and build args (for
  example the PyTorch CUDA tag `TORCH_CUDA` in `Dockerfile.x86`).

## No environment variables

The app does not rely on environment variables for configuration, because a
terminal session can silently change them. The JSON config is the only source of
truth and the app writes fully resolved files from it.

- Committed compose files contain no `${...}` interpolation.
- `tfc` passes everything explicitly (`-p`, `-f`) and runs docker with a cleaned
  environment (strips `COMPOSE_*` and `TFC_*`).
- Paths inside the container are fixed; only host paths are configurable:
  `/workspace`, `/data/logs`, `/data/rosbags`, `/data/models`, ...
  Programs in the container write to these fixed paths.
- `tfc_paths.env` and the `/etc/bash.bashrc` sourcing from jetson-setup go away.
  No code in vehicle/core/io/simulation reads `TFC_*` variables today.
- Exception: `tfc enter` reads `DISPLAY`/`XAUTHORITY` from the launching
  terminal, because they describe that X session (X11 cookie logic ported from
  the `jetson` script).

## Compose layout

Committed in `autonomous-systems-docker` on `main`:

- `compose.yaml`: shared base (`runtime: nvidia`, privileged, host network, X11,
  `/dev` bind mount so cameras and other devices are reachable, D-Bus, udev,
  the fixed container mounts).
- `compose.x86.yaml` / `compose.arm.yaml`: only set `build.dockerfile` to
  `Dockerfile.x86` / `Dockerfile.arm`.

Generated by the app (not committed): `~/.config/tfc-devenman/compose.yaml` with
project `name`, `container_name`, `image`, volumes and `working_dir`. Compose
merges volumes by container path, so this override replaces the base
`/workspace` mount.

```bash
docker compose -p tfc-autonomous -f compose.yaml -f compose.<x86|arm>.yaml \
  -f ~/.config/tfc-devenman/compose.yaml <command>
```

If a hardware-specific extra is ever needed again (e.g. Argus for a CSI camera
on a Jetson), it becomes an optional overlay that tfc-devenman adds only on that
hardware.

## Container

One image per architecture and one container. Settings: container name, list of
mounts (host folder, container path, read-only), which host folder is mounted at
`/workspace`, and the default `tfc enter` target.

- The default mounts the whole `repositories/` folder, so every repo is
  reachable without recreating the container.
- `tfc enter <id>` enters in that repo's ROS workspace. The app computes the
  container path from the repo's host folder, its `workspace` field and the
  mounts, so it follows any change to folders or mounts. Example:
  `tfc enter simulation` ->
  `/workspace/autonomous-systems-simulation/ros2_ws`.
- `tfc enter` with no argument uses `container.default_enter` (a repo id or an
  absolute container path; default `vehicle`).
- `tfc enter /some/container/path` is also accepted for anything else.
- If a repo's host folder is not inside any mount, `tfc enter <id>` explains
  that, and Review warns about it when the config changes.
- The Dashboard "Open in..." menu lists the repos by name and does the same.
- Changing the default enter target applies immediately; changing a mount
  requires recreating the container and is flagged in Review, never silent.

## Folders, repositories and where tfc enter opens

- Folders are a tree under the root folder. In the GUI the user adds a folder
  by picking its parent and a name (optionally making it available in the
  container), renames or removes folders; nobody types `${...}`. In the config
  each folder is still `"key": "${parent}/name"`.
- Only the root folder and `repositories` are required. Removing a recommended
  folder is stored as `null` in config.json (e.g. `"layout": {"rosbags": null}`)
  so it does not come back with the recommendations. Folders already on disk are
  never deleted. `models` is not in the recommendations (add it if needed).
- Each folder shows what it is for (tooltip and caption) and its path inside
  the container when it is mounted.
- Branches are chosen from the repository's real branches (`git ls-remote
  --heads`, before cloning) in a `CommandPalette` search, so the branch always
  exists.
- Nothing about repository layout is hardcoded. The whole `repositories`
  folder is mounted at `/workspace`; each repository has a `workspace` field
  (path inside the repo, `.` for vehicle, `ros2_ws` for simulation) used by
  `tfc enter <repo>`. It is editable per repo (Edit dialog in the GUI, or
  `tfc config set repos.<id>.workspace <path>`), as are the folder, URL and
  submodules. Extra repositories can be added the same way.
- Existing clones (`clones.py`): the repositories folder is scanned whenever it
  changes (`git remote get-url origin` per subfolder, URLs normalized so SSH and
  HTTPS match). Found repositories show "Already cloned in <folder>" with their
  current branch (read-only) and are skipped by the plan; one found under
  another folder name gets its folder setting updated to that name; a
  configured folder that holds another repository shows an inline error, and
  the plan fails that task with "Folder holds another repository".
- In the GUI the ROS workspace is picked from the folders that exist in the
  selected branch (`repo_tree.py`): the local clone is read when present,
  otherwise a temporary tree-only clone (`--depth 1 --filter=blob:none
  --no-checkout`, no file contents). Suggestions come first: the repository
  root when it holds ROS packages, and folders with a `src/` of packages; then
  every folder, searchable. Changing the branch re-checks that the chosen
  folder still exists.

## Saved data (XDG)

- `~/.config/tfc-devenman/config.json`: user config, storing only values that
  differ from the recommended defaults shipped with the app. Has `version`.
- `~/.config/tfc-devenman/config.draft.json`: in-progress first-run wizard answers.
- `~/.config/tfc-devenman/compose.yaml`: generated compose override.
- `~/.local/state/tfc-devenman/state.json`: what the app created (folders, bashrc
  block, launcher, container) so features can be removed cleanly. While an
  apply runs it also holds a journal entry (`run`: its log file and the task in
  progress); an entry found at startup means the last apply was interrupted.
- `~/.local/state/tfc-devenman/apply.lock`: OS file lock held by the one apply
  (or `tfc build`/`up`/`stop`/`down`) in progress, released by the OS if the
  process dies.
- Logs of applied changes and image builds for the Activity page under
  `~/.local/state/tfc-devenman/logs/`, written when a run starts and updated
  after every task (`state`: running, finished or interrupted).

Example config (only customized values are stored; this shows the full shape):

```json
{
  "version": 1,
  "ui": { "theme": "system", "text_scale": 1.0 },
  "layout": { "root": "~/tfc-autonomous", "code": "${root}/repositories", "data": "${root}/data" },
  "repos": {
    "vehicle": { "branch": "feat/my-branch" },
    "io": { "enabled": false },
    "extra": [
      { "id": "lanes", "url": "git@github.com:TecnicoFuelCell/Advanced-Lane-Detection.git",
        "branch": "master", "folder": "Advanced-Lane-Detection", "workspace": "." }
    ]
  },
  "container": {
    "name": "tfc-autonomous",
    "mounts": [
      { "host": "${code}", "container": "/workspace" },
      { "host": "${data}/logs", "container": "/data/logs" },
      { "host": "${data}/rosbags", "container": "/data/rosbags" }
    ],
    "default_enter": "vehicle"
  },
  "shell": { "enabled": true, "aliases": { "tfce": "tfc enter" } },
  "desktop": { "enabled": false, "terminal": "auto" }
}
```

## Import / export

- Export writes a `.tfc.json` file: customized values only (default) or full
  resolved config; optional machine-specific values. Header with schema version,
  app version, date, source platform/hostname. Paths are portable (`~`,
  `${root}`-style references). Never exports state, drafts or logs.
- Import validates schema/version (migrates older), adapts to this machine
  (re-detects platform, flags missing folders and container name collisions),
  previews a diff, and never applies directly: it fills the settings and the
  user goes through Review & apply.

## CLI

`tfc build | up | enter [repo-id | path] | stop | down | logs | ps | status | doctor | apply`.
`tfc enter` completes repo ids from the catalog in bash. Clear errors for a
restarting or missing container, an unknown repo id, or a repo that is not
mounted. Keep `jetson` as a thin wrapper around `tfc` temporarily.

## GUI screens

### Window frame

- FluentQt `Window` + `TitleBar` containing: logo, app name, a text size
  button and the light/dark toggle (sun/moon). Both are on every page.
  - Theme is saved as `ui.theme` (`light` / `dark` / `system`).
  - Text size opens a `Flyout` with a 4-step `Slider` (Small 90%, Default
    100%, Large 115%, Larger 130%) and Reset; also Ctrl + / Ctrl - / Ctrl 0.
    Applied with `fluentqt.set_font_scale()` and saved as `ui.text_scale`.
- `NavigationView` on the left, only after setup is complete. Hidden during the
  wizard.
- Edits in management pages accumulate as pending changes; an `InfoBar`
  "N pending changes · Review & apply" opens the same Review & apply screen as
  the wizard.

### App start

- The window opens at once with a FluentQt `SplashScreen` over the content
  area (TFC mark, "Autonomous Environment Manager", "Development environment") showing
  the real startup steps: Detecting this computer (platform/GPU detection runs
  in the background), Loading your settings, Opening. It stays at least 0.8 s,
  then hands the mark over to the title bar. Theme and text size are applied
  before the splash, and the title-bar buttons already work.
- No `config.json` -> start screen + wizard (full width, no nav pane).
- Draft exists -> resume the wizard at the saved step.
- Config exists -> Dashboard with nav pane.

### Start screen (not a stepper step)

System check runs automatically (compact pass/fail list, SSH access note). Two
large buttons: **Start with recommended settings** and **Import configuration
file** (file picker or `FileDropZone`). Blocking failures disable both buttons
and show the fix inline.

### Wizard (`Stepper`, 4 steps)

1. **Workspace**: folders (root picker, child folders, live `TreeView` preview)
   then repositories (one `SettingCard` per repo: switch, branch, target folder,
   submodules).
2. **Docker**: image section (platform, tag, build args, build now/later) then
   the container (name, mounts table, default enter target as a repo dropdown).
3. **Shortcuts**: shell integration and desktop launcher. Optional, has Skip.
4. **Review & apply**: planned changes grouped by area (create / modify /
   remove / recreate container, destructive ones highlighted). After Apply the
   same rows show live status, with `ProgressBar`, collapsible log, Retry failed
   and Finish. While the image builds, the build view (below) takes over the
   content area.
   - Saving the settings is the first task ("Settings · Save settings", caption
     listing what changes, `modules/settings.py`) whenever they differ from the
     saved file. Some settings change nothing on the computer until used (`tfc
     enter` default, a repository's ROS workspace, branch or submodules of a
     repository already cloned); for them saving is the whole apply, so a
     pending change never ends in "nothing to change".
   - The image is rebuilt when its build inputs change: the build records a
     fingerprint of the platform and build args in state.json
     (`container.build_hash`); a different fingerprint plans "Rebuild image
     (build settings changed)" and a container recreate.

Footer: Use recommended, Cancel, Back, Next. After an import, Skip to Review is
available. Combined steps use `SettingGroup` headers or `Expander`s for advanced
options. Finish switches to the Dashboard and shows the nav pane. Re-running the
wizard from Settings uses the same layout prefilled with the current config.

### Image build view

Shown during Apply when the image builds, and from Docker > Rebuild.

- Determinate `ProgressBar` driven by BuildKit plain output
  (`docker compose build --progress=plain`; `#N [k/M] ...` lines give step k of
  M), with the current step text, elapsed time, and cached/running/done state.
- Live terminal output panel: monospace, auto-scroll that pauses when the user
  scrolls up, ANSI codes stripped, copy and save log.
- Cancel (stops the build process), and on failure an `InfoBar` with the
  failing step and Retry.
- Full log kept in `~/.local/state/tfc-devenman/logs/` and listed on the Activity
  page.

### Management area (nav items mirror the wizard)

- **Dashboard** (home icon): container card, repo summary (branch, dirty),
  recent activity. Container states: checking (actions disabled); not created
  (only "Create container", which opens Review & apply); exists but not created
  by tfc-devenman, e.g. left over from the old jetson setup (warning + Review &
  apply to replace it, other actions hidden); running (Enter, Open in, Stop);
  stopped (Enter starts it, Open in, Start). Status uses
  `docker inspect --type container`; ownership comes from state.json.
- **Workspace** (folder): folders and repositories (status, branch, pull, open
  folder, re-clone, add custom repo, workspace path per repo).
- **Docker** (cube): image (last build, Rebuild opens the build view) and the
  container (name, mounts, default enter target).
- **Shortcuts** (terminal/window): shell integration and launcher.
- **Activity** (history): list of runs -> the steps of a run grouped like
  Review & apply (status, reason, duration, failure banner) -> the output of
  one step. Never a single wall of text.
- **Settings** (gear, bottom): theme, text size, re-run wizard, open config file,
  import / export, reset all to recommended, check for updates, about.

Every editable field has a reset-to-recommended action and a "customized"
marker when it differs from the default.

Future (not now): **Rosbags & Recording** page (choose topics, save under
`/data/rosbags`, automatic logging when launching).

## Error feedback

One system everywhere (GUI and CLI). Mockups: `design/direction/error-*.png`.

### Severity: same icon and color everywhere

| Severity | Icon (Fluent, outline) | Color token | Meaning |
|---|---|---|---|
| Info | `info` | `systemInfo` | Neutral notice |
| Success | `checkmark_circle` | `systemSuccess` | Done |
| Warning | `warning` | `systemCaution` | Done, but needs attention; never stops the run |
| Error | `dismiss_circle` | `systemCritical` | Failed; stops the run or blocks Next |
| Blocked | `subtract_circle` | `textTertiary` | Not run because something it depends on failed |

Color is never the only signal: every state has its icon and a word.

### Where feedback appears (closest to the cause first)

1. **Field / row**: invalid input or a broken mount shows a message directly
   under the row (critical icon + one caption line); the editor uses the
   `Field` error state. Validation runs as the user types.
2. **Task row** (Review & apply): failed task gets the error icon, a one-line
   reason, and its action (Show output). Tasks that depend on it show Blocked.
3. **Group header**: counts with status icons (e.g. ✕ 1). A group with an
   error expands automatically; groups with only successes stay collapsed.
4. **Page**: one `InfoBar` at the top only when the whole run stops or the page
   cannot continue ("Setup stopped · Finished tasks are kept. Fix the problem,
   then retry."). Single line when it fits, multi-line when narrow. At most one
   page-level bar per severity.
5. **Navigation**: the wizard `Stepper` item switches to its Error state; after
   setup, the `NavigationView` item shows an `InfoBadge` with the error count.
6. **Progress**: progress bars switch to their error style
   (`setShowError(True)`); in the build view the failed step's segment is red
   and the legend shows "Failed".
7. **Background events** (e.g. a log could not be saved, the container stopped
   while the app is open): a `Toast` with one action. Never for errors the user
   must fix to continue.
8. **Confirmations**: a `ContentDialog` only before destructive or irreversible
   actions (cancel a running setup, remove folders or the container, turn off a
   feature that deletes files).

### Behavior

- The run stops at the first error. Finished tasks are kept (never rolled back
  automatically). The footer's primary button becomes **Retry**, which resumes
  from the failed task. Cancel keeps what is done and returns to the review.
- Warnings never stop the run.
- Blocking problems disable the action they block (Next, Start, Import) and say
  why next to it ("Fix the 2 failed checks to continue").
- Focus moves to the first error; screen readers get the error text.
- One retry action per screen: the footer Retry is the run-level action;
  rows and bars only offer local actions (Show output, Copy error, Copy
  command, a help link).

### Changed outside the app

- The computer is compared with the **saved** settings (`src/tfc_devenman/drift.py`:
  the plan against the saved settings, each task turned into a short sentence;
  state.json tells "was removed" from "not created yet"). Unsaved edits are not
  counted. Checked in the background when the management area opens, on page
  changes, when the window becomes active again (at most every 5 s) and after
  every apply.
- Also while the app is open, without polling (`gui/watcher.py`): kernel file
  notifications (QFileSystemWatcher / inotify) on the folders and files the app
  manages, one level deep (repositories folder, data folders, `~/.local/bin`,
  app-menu folder, `~/Desktop`, `~/.bashrc`, the compose override; never inside a
  repository, never `$HOME` itself), and one `docker events` stream filtered to
  our container and image (reconnects with back-off when Docker restarts).
  Bursts are debounced to one check after 0.8 s; events during an apply are
  ignored. Docker events also update the Dashboard status in place. A safety
  re-check every 60 s while the window is visible covers what is not watched.
  Idle cost: no CPU, one `docker events` process.
- Shown without dialogs: a warning count on the Workspace / Docker / Shortcuts
  navigation items, a "Changed outside the app" bar on that page and a summary
  bar on the Dashboard, both with Review & apply; a removed repository is marked
  on its row (Workspace and Dashboard).
- Not drift: a stopped container, a repository on another branch or with
  uncommitted changes (the app never switches branches or touches code).

### One apply at a time, always visible, never half-done

- Only one apply runs at a time, across the app and the CLI (`apply.lock`).
  While it runs, Rebuild image, Create container, Start/Stop, Review & apply
  and Open wizard wait; a second request opens the running apply instead. A
  busy lock from another process shows "Another apply is running".
- A run ends as succeeded or failed. Failed runs are retried (plan + apply
  again: finished tasks are skipped).
- The run stays visible on every page: a title-bar indicator (ring, "Applying
  k of M", current task) and, in the management area away from Review &
  apply, a bar with Show progress. After it ends, the result (Changes applied
  / Apply failed) stays in both places until the user opens it.
- Each task is all-or-nothing: clones go to a hidden `.<folder>.tfc-partial`
  sibling and are renamed into place when complete; files are written to a
  temporary file, synced and renamed; Docker only swaps the image tag when a
  build completes, and a container missing after an interrupted recreate is
  planned again. State is recorded after each task succeeds.
- Closing the app during a run asks first, then stops the running task and
  closes once it has stopped.
- If the process dies anyway (power loss), the next start (app or `tfc
  apply`) takes the lock, removes `*.tfc-partial` folders, marks the run
  Interrupted in Activity, and the Dashboard says "Last apply stopped during
  <task>" with Review & apply.

### Message structure

- **Title**: what failed, in a few words ("No space left on device").
- **One line**: impact and fix ("The image needs about 25 GB free. Free up disk
  space, then retry.").
- **One action** at most in the message (Copy error, Copy command, help link).
- Raw output, stack traces and exit codes stay in the log (Show output, Copy
  error), never in the message itself.
- Fixes that need sudo are shown as a command with a Copy button, never run
  silently.

### Known-error catalog

Like repositories, friendly messages are data: `src/tfc_devenman/data/errors.json`
maps patterns in command output to a title, a one-line fix, and an optional
command or help link. Initial entries:

| Pattern (example) | Title | Fix |
|---|---|---|
| `Permission denied (publickey)` | No SSH access to {repo} | Add an SSH key to GitHub (help link) |
| `permission denied while trying to connect to the Docker daemon` | Docker permission | `sudo usermod -aG docker $USER`, then log out and back in |
| `unknown or invalid runtime name: nvidia`, `CDI spec not found` | Docker is not set up for NVIDIA GPUs | `sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker` (help link) |
| `No space left on device` | No space left on device | Free up disk space, then retry |
| `Could not resolve host` / timeouts | No network connection | Check the connection, then retry |
| `Remote branch .* not found` | Branch not found | Pick another branch for {repo} |
| `already exists and is not an empty directory` | Folder is not empty | Choose another folder or empty it |

Unknown errors fall back to "{task} failed" + the last error line, with Show
output.

### CLI

`tfc` prints the same title and fix, uses the same catalog, and exits non-zero:

```
✕ Build image failed: No space left on device
  The image needs about 25 GB free. Free up disk space, then run: tfc build
  Full log: ~/.local/state/tfc-devenman/logs/2026-12-20-build.log
```

## Visual rules

- Only FluentQt theme tokens, typography roles, spacing scale and corner radii.
  No hard-coded colors, pixel sizes or stylesheets. The default Fluent accent
  is the only accent (no brand seed); the TFC logo (`../branding/`) is used for
  the title-bar mark and app icon. Status colors only for status.
- Keep text to a minimum: group items, use icons with counts, show details on
  demand (tooltip or expand). Rows never carry description lines or info
  icons: list rows are `widgets.HoverRow`, which shows a faint highlight on
  hover and the details (what it is for, paths, URL) in a FluentQt `ToolTip`;
  status icons explain themselves in their tooltip.
- 4 px grid, consistent row/card heights and control sizes. Pages use a max
  content width of 880 px, left-aligned (like Windows Settings) so labels and
  their right-side status stay close; the image build view fills the width.
- No text overflow: no fixed-width labels; descriptions wrap; long paths and
  names elided in the middle with the full value in a tooltip; minimum window
  size; nav pane collapses to icons and stepper becomes compact when narrow.
  Row heights derive from font metrics (never fixed pixel heights), and the
  monospace font follows `fluentqt.font_scale()`, so every text size from 90%
  to 130% fits. Check light/dark, narrow/normal width, text size 90/100/130%,
  display scale 100/150/200%, long values.
- Icons: only the Fluent UI System Icons bundled with FluentQt (`Icons` /
  `FontIcon`), one central action-to-icon map, outline by default and filled
  only for selected/active. Icon-only buttons need a tooltip and accessible name.
- Stepper and nav use the same names and icons. Full keyboard navigation.

## Packaging

- One PyInstaller onedir bundle per architecture (x86_64, aarch64), built on
  Ubuntu 24.04 (`packaging/tfc-devenman.spec`; `packaging/build.sh` locally). It
  bundles Python, Qt, FluentQt, the data files and the X11 libraries Qt's xcb
  plugin needs (`libxcb-cursor0` and friends, placed next to Qt's libraries).
  Not onefile (unpacks to `/tmp` on every launch), not AppImage (needs
  `libfuse2`), not Flatpak/Snap (sandboxing conflicts with Docker, SSH keys and
  `~/.bashrc`), not `.deb` (needs root). Runs on glibc 2.39+ (Ubuntu 24.04,
  JetPack 7).
- One executable for both: `tfc-devenman` opens the app, `tfc-devenman cli <command>`
  is the command line (`src/tfc_devenman/entry.py`). No system Python is needed.
  The bundle restores `LD_LIBRARY_PATH` and Qt plugin variables so programs it
  starts (docker, git, terminals) use the system libraries.
- Install for the user, no root (`src/tfc_devenman/install.py`): the bundle is
  copied to `~/.local/share/tfc-devenman/versions/<version>/` (temporary folder,
  then rename), `~/.local/bin/tfc-devenman` is a script that runs it, and
  `~/.local/share/applications/tfc-devenman.desktop` is the app-menu entry. The
  `tfc` launcher, aliases and desktop launchers call `~/.local/bin/tfc-devenman cli`,
  so a new version only rewrites that script. The previous version is kept.
  Offered by the app when started from a download (Start page, Dashboard,
  Settings), or `tfc-devenman cli install-app`. Uninstall (Settings or
  `tfc uninstall-app`) removes the app and the shortcuts that run it; settings,
  repositories, image and container stay.
- `packaging/install.sh` (one line: `curl -fsSL
  .../releases/latest/download/install.sh | bash`): checks Linux, CPU and glibc,
  downloads `tfc-devenman-linux-<arch>.tar.gz` from the latest (or `--version`)
  release, verifies `SHA256SUMS`, then runs `install-app` from it. Asset names
  carry no version so `releases/latest/download/<name>` always works.
- Releases (`.github/workflows/release.yml`): pushing tag `vX.Y.Z` (must match
  `__version__`) builds on `ubuntu-24.04` and `ubuntu-24.04-arm`, runs the tests,
  smoke-tests the bundle (`--smoke-test`, `cli --version`), runs it and
  `install-app` in a clean `ubuntu:24.04` container without Python, then
  publishes the archives, `SHA256SUMS` and `install.sh`. Running the workflow by
  hand builds the archives without publishing.
- Updates (`src/tfc_devenman/update.py`): the app asks GitHub's public API for
  the latest release when the management area opens (at most once a day,
  cached in `~/.local/state/tfc-devenman/update.json`; never in demo mode) and
  from Settings › About › Check for updates. A newer version shows a bar on the
  Dashboard (lowest priority) and a row in Settings with What's new and
  Download and install: the archive for this CPU is downloaded, verified
  against the release's `SHA256SUMS`, unpacked and installed next to the
  current version (same atomic install, previous version kept, the running
  version never deleted), then Restart now starts the new version. Not while an
  apply runs. From source (not the bundle) the row only says "update with git
  pull". CLI: `tfc update` (`--check`, `--yes`).

## Changes in autonomous-systems-docker

A single `main` branch (prepared locally, staged for review, not pushed),
based on `jetson` plus the compose split:

- `Dockerfile.x86` (from `desktop`) and `Dockerfile.arm` (from `jetson`).
- `compose.yaml` + `compose.x86.yaml` / `compose.arm.yaml`, without `${...}`
  interpolation; `docker-compose.yml` removed. Service name `tfc-autonomous`
  (matches `compose_service` in `repos.json`).
- ZED X daemon, Argus and nvcam mounts and fixed `/dev/video*` / `/dev/dri`
  devices removed (no code uses them; privileged + `/dev` cover devices).
- `.bashrc.example` writes logs to `/data/logs`.
- `jetson` is a thin wrapper mapping the old commands to `tfc`.
- CI builds both architectures on `main` and checks the compose files merge and
  contain no `$` variables. `jetson` and `desktop` branches are frozen.
- The earlier local branches `feat/tfc-devenman-jetson` / `feat/tfc-devenman-desktop`
  are superseded.
