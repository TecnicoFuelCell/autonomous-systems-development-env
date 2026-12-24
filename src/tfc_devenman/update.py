"""Check GitHub for a newer release of the app, download it and install it for the user.

The release workflow publishes tfc-devenman-linux-<arch>.tar.gz and SHA256SUMS. A
new version is installed next to the current one (install.install), so the running
app keeps working until it is restarted, and the previous version is kept.
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import shutil
import socket
import ssl
import tarfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from tfc_devenman import __version__, install
from tfc_devenman.paths import AppPaths, read_text, write_text_atomic

REPO = "TecnicoFuelCell/autonomous-systems-environment-manager"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
CHECK_INTERVAL = 24 * 3600  # automatic checks: at most once a day (GitHub allows 60 anonymous requests/hour)
CHUNK = 256 * 1024


class UpdateError(Exception):
    def __init__(self, title: str, fix: str = ""):
        super().__init__(title)
        self.title = title
        self.fix = fix


@dataclass
class Release:
    version: str
    page: str
    archive_url: str | None
    sums_url: str | None


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def is_newer(candidate: str, current: str | None = None) -> bool:
    a, b = parse_version(candidate), parse_version(current or __version__)
    return a is not None and b is not None and a > b


def asset_name(machine: str | None = None) -> str:
    machine = (machine or platform.machine()).lower()
    arch = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return f"tfc-devenman-linux-{arch}.tar.gz"


# The bundled OpenSSL may look for root certificates where the build machine kept them;
# the system's bundle is loaded as well so HTTPS works on every distribution.
SYSTEM_CA_FILES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem")


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    for path in SYSTEM_CA_FILES:
        if Path(path).is_file():
            try:
                ctx.load_verify_locations(cafile=path)
                break
            except (OSError, ssl.SSLError):
                continue
    return ctx


def _open(url: str, timeout: float):
    headers = {"User-Agent": f"tfc-devenman/{__version__}", "Accept": "application/vnd.github+json"}
    return urlopen(Request(url, headers=headers), timeout=timeout, context=_ssl_context())


def why(exc: BaseException) -> str:
    """What went wrong talking to GitHub, in words (the reason, not just 'network')."""
    reason = getattr(exc, "reason", exc)
    text = str(reason) or type(reason).__name__
    if isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in text:
        return f"The secure connection to GitHub could not be verified ({getattr(reason, 'verify_message', text)})."
    if isinstance(reason, socket.gaierror):
        return "GitHub's address could not be found (DNS). Check the network connection."
    if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in text:
        return "GitHub did not answer in time. Try again."
    if "unknown url type: https" in text:
        return "This build cannot open secure (HTTPS) connections."
    if isinstance(exc, ValueError) and not isinstance(exc, OSError):
        return "GitHub sent an answer that could not be read. Try again later."
    return f"Could not connect to GitHub: {text}"


def latest(timeout: float = 15) -> Release:
    try:
        with _open(LATEST_API, timeout) as res:
            data = json.load(res)
    except HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("No release published yet") from None
        raise UpdateError("Could not check for updates", f"GitHub answered {exc.code}. Try again later.") from None
    except (URLError, OSError, ValueError) as exc:
        raise UpdateError("Could not check for updates", why(exc)) from None
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets", [])}
    return Release(str(data.get("tag_name", "")).lstrip("v"), data.get("html_url") or RELEASES_PAGE,
                   assets.get(asset_name()), assets.get("SHA256SUMS"))


def check(paths: AppPaths, force: bool = False) -> Release | None:
    """A newer release than this one, or None. Without force, GitHub is asked at most once a day."""
    cache = paths.state_dir / "update.json"
    if not force:
        try:
            saved = json.loads(read_text(cache) or "{}")
        except ValueError:
            saved = {}
        if time.time() - saved.get("checked", 0) < CHECK_INTERVAL:
            try:
                release = Release(**saved["release"]) if saved.get("release") else None
            except TypeError:  # written by another version of the app
                release = None
            else:
                return release if release and is_newer(release.version) else None
    release = latest()
    write_text_atomic(cache, json.dumps({"checked": time.time(), "release": asdict(release)}) + "\n")
    return release if is_newer(release.version) else None


def download(release: Release, folder: Path, progress: Callable[[int, int], None] | None = None,
             cancelled: Callable[[], bool] | None = None) -> Path:
    """Download this computer's archive into `folder` and verify it against SHA256SUMS."""
    name = asset_name()
    if not release.archive_url or not release.sums_url:
        raise UpdateError("No download for this computer in this release", f"{name} is missing.")
    try:
        with _open(release.sums_url, 30) as res:
            sums = res.read().decode("utf-8", errors="replace")
        expected = next((ln.split()[0] for ln in sums.splitlines() if ln.strip().endswith(" " + name)), None)
        if expected is None:
            raise UpdateError("The release has no checksum for this download", f"{name} is not in SHA256SUMS.")
        target = folder / name
        digest = hashlib.sha256()
        with _open(release.archive_url, 60) as res, open(target, "wb") as out:
            total = int(res.headers.get("Content-Length") or 0)
            done = 0
            while chunk := res.read(CHUNK):
                if cancelled and cancelled():
                    raise UpdateError("Update cancelled")
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except (URLError, OSError) as exc:
        if isinstance(exc, HTTPError):
            raise UpdateError("Download failed", f"GitHub answered {exc.code}. Try again later.") from None
        raise UpdateError("Download failed", why(exc)) from None
    if digest.hexdigest() != expected:
        raise UpdateError("The download is damaged", "The checksum does not match. Try again.")
    return target


def install_release(paths: AppPaths, release: Release, progress: Callable[[int, int], None] | None = None,
                    cancelled: Callable[[], bool] | None = None) -> install.Installed:
    """Download, verify, unpack and install `release` next to the current version."""
    work = paths.install_dir / f".update-{release.version}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        archive = download(release, work, progress, cancelled)
        unpacked = work / "unpacked"
        try:
            with tarfile.open(archive) as tar:
                tar.extractall(unpacked, filter="data")
        except (tarfile.TarError, OSError) as exc:
            raise UpdateError("Could not unpack the update", str(exc)) from None
        try:
            return install.install(paths, unpacked / "tfc-devenman", release.version)
        except install.InstallError as exc:
            raise UpdateError(exc.title, exc.fix) from None
    finally:
        shutil.rmtree(work, ignore_errors=True)
