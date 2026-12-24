"""Checking GitHub for a newer release and installing it (network replaced by a fake)."""

import hashlib
import io
import json
import tarfile
from urllib.error import HTTPError

import pytest

from tfc_devenman import install, update


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def make_archive() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in ((f"tfc-devenman/{install.EXECUTABLE}", b"#!/bin/sh\n"),
                           ("tfc-devenman/_internal/marker", b"0.2.0")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def fake_github(monkeypatch, version="v0.2.0", archive=None, sums=None):
    archive = archive if archive is not None else make_archive()
    name = update.asset_name()
    sums = sums if sums is not None else f"{hashlib.sha256(archive).hexdigest()}  {name}\n"
    release = {"tag_name": version, "html_url": "https://github.com/x/releases/tag/" + version,
               "assets": [{"name": name, "browser_download_url": "https://dl/archive"},
                          {"name": "SHA256SUMS", "browser_download_url": "https://dl/sums"}]}
    calls = []

    def fake_open(url, timeout):
        calls.append(url)
        body = {update.LATEST_API: json.dumps(release).encode(), "https://dl/archive": archive,
                "https://dl/sums": sums.encode()}[url]
        return FakeResponse(body)

    monkeypatch.setattr(update, "_open", fake_open)
    return calls


def test_versions_and_archive_names():
    assert update.is_newer("0.2.0", "0.1.9") and update.is_newer("v1.0.0", "0.9.9")
    assert not update.is_newer("0.1.0", "0.1.0") and not update.is_newer("nightly", "0.1.0")
    assert update.asset_name("x86_64") == "tfc-devenman-linux-x86_64.tar.gz"
    assert update.asset_name("arm64") == "tfc-devenman-linux-aarch64.tar.gz"


def test_check_finds_a_newer_release_and_asks_github_once_a_day(monkeypatch, paths):
    calls = fake_github(monkeypatch)
    monkeypatch.setattr(update, "__version__", "0.1.0")
    release = update.check(paths)
    assert release.version == "0.2.0" and release.archive_url == "https://dl/archive"
    assert update.check(paths).version == "0.2.0" and calls.count(update.LATEST_API) == 1
    update.check(paths, force=True)
    assert calls.count(update.LATEST_API) == 2
    monkeypatch.setattr(update, "__version__", "0.2.0")
    assert update.check(paths, force=True) is None


def test_no_release_yet_is_a_clear_message(monkeypatch, paths):
    def not_found(url, timeout):
        raise HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(update, "_open", not_found)
    with pytest.raises(update.UpdateError, match="No release published yet"):
        update.check(paths, force=True)


def test_connection_failures_say_why(monkeypatch, paths):
    import socket
    import ssl
    from urllib.error import URLError

    cert = ssl.SSLCertVerificationError(1, "certificate verify failed")
    cert.verify_message = "unable to get local issuer certificate"
    cases = {
        URLError(cert): "could not be verified (unable to get local issuer certificate)",
        URLError(socket.gaierror(-3, "Temporary failure in name resolution")): "address could not be found",
        URLError(TimeoutError("timed out")): "did not answer in time",
        URLError("unknown url type: https"): "cannot open secure (HTTPS) connections",
        URLError(ConnectionRefusedError(111, "Connection refused")): "Could not connect to GitHub: [Errno 111]",
    }
    for exc, expected in cases.items():
        def failing(url, timeout, exc=exc):
            raise exc

        monkeypatch.setattr(update, "_open", failing)
        with pytest.raises(update.UpdateError) as caught:
            update.check(paths, force=True)
        assert expected in caught.value.fix, (expected, caught.value.fix)


def test_the_system_certificate_bundle_is_loaded(monkeypatch, tmp_path):
    import ssl

    bundle = tmp_path / "ca.crt"
    bundle.write_text("")
    loaded = []
    monkeypatch.setattr(update, "SYSTEM_CA_FILES", (str(tmp_path / "missing.crt"), str(bundle)))
    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", lambda self, cafile=None, **k: loaded.append(cafile))
    update._ssl_context()
    assert [f for f in loaded if f] == [str(bundle)]  # Windows also loads its own store (cadata, no file)


def test_install_release_verifies_unpacks_and_installs(monkeypatch, paths):
    fake_github(monkeypatch)
    seen = []
    done = update.install_release(paths, update.latest(), lambda d, t: seen.append((d, t)))
    assert done.version == "0.2.0" and install.installed_version(paths) == "0.2.0"
    assert (done.path / "_internal" / "marker").read_text() == "0.2.0"
    assert seen and seen[-1][0] == seen[-1][1]
    assert not list(paths.install_dir.glob(".update-*"))


def test_a_damaged_download_installs_nothing(monkeypatch, paths):
    fake_github(monkeypatch, sums=f"{'0' * 64}  {update.asset_name()}\n")
    with pytest.raises(update.UpdateError, match="damaged"):
        update.install_release(paths, update.latest())
    assert install.installed_version(paths) is None
    assert not list(paths.install_dir.glob(".update-*"))
