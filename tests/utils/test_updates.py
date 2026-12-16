"""Tests for kvm_serial/utils/updates.py"""

import sys

import pytest

from kvm_serial.utils import updates
from kvm_serial.utils.updates import InstallKind

# Placeholder for the running version: older than any release, and never publishable
# (PyPI rejects "+local" versions).
CURRENT = "0.0.0+test"

_DL = "https://github.com/sjmf/kvm-serial/releases/download/v1.6.0/"

# The builds build-binaries.yml publishes, as (kind, sys.platform, platform.machine(), name)
PUBLISHED = [
    (InstallKind.FROZEN, "darwin", "arm64", "KVM-Serial-v1.6.0-macOS-arm64.dmg"),
    (InstallKind.FROZEN, "darwin", "x86_64", "KVM-Serial-v1.6.0-macOS-x86_64.dmg"),
    (InstallKind.FROZEN, "win32", "AMD64", "KVM-Serial-v1.6.0-Windows-x86_64.exe"),
    (InstallKind.DEB, "linux", "x86_64", "KVM-Serial-v1.6.0-Linux-x86_64.deb"),
    (InstallKind.APPIMAGE, "linux", "x86_64", "KVM-Serial-v1.6.0-Linux-x86_64.AppImage"),
    (InstallKind.RPM, "linux", "x86_64", "KVM-Serial-v1.6.0-Linux-x86_64.rpm"),
]

# Shape of GitHub's "latest release" response (as returned for v1.5.8), trimmed to the
# fields used, with the asset names build-binaries.yml produces from v1.6.0.
RELEASE_JSON = {
    "tag_name": "v1.6.0",
    "html_url": "https://github.com/sjmf/kvm-serial/releases/tag/v1.6.0",
    "draft": False,
    "prerelease": False,
    "assets": [{"name": "SHA256SUMS", "browser_download_url": _DL + "SHA256SUMS"}]
    + [{"name": name, "browser_download_url": _DL + name} for *_, name in PUBLISHED],
}


def _parse(data) -> updates.ReleaseInfo:
    """parse_release() for data that must parse, so tests can use the result directly."""
    release = updates.parse_release(data)
    assert release is not None
    return release


class TestParseVersion:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("1.5.8", (1, 5, 8)),
            ("v1.5.8", (1, 5, 8)),
            ("V2.0.1", (2, 0, 1)),
            ("1.6", (1, 6)),
            ("1.6.0", (1, 6)),  # Trailing zeros dropped
            ("0.0.0+test", (0,)),
            ("1.6.0rc1", (1, 6)),  # Suffix ignored
            (" 1.5.8\n", (1, 5, 8)),
        ],
    )
    def test_parses(self, text, expected):
        assert updates.parse_version(text) == expected

    @pytest.mark.parametrize("text", ["unknown", "", "v", "latest", None, 158])
    def test_unparseable_returns_none(self, text):
        assert updates.parse_version(text) is None


class TestIsNewer:
    @pytest.mark.parametrize(
        "latest, current",
        [
            ("v1.5.9", "1.5.8"),
            ("v1.6.0", "1.5.8"),
            ("v1.10.0", "1.9.0"),  # Numeric, not string, comparison
            ("v2.0", "1.99.99"),
            ("v1.5.8", CURRENT),
        ],
    )
    def test_newer(self, latest, current):
        assert updates.is_newer(latest, current)

    @pytest.mark.parametrize(
        "latest, current",
        [
            ("v1.5.8", "1.5.8"),  # Same
            ("v1.6", "1.6.0"),  # Same, different spelling
            ("v1.5.7", "1.5.8"),  # Older (running a dev build ahead of the release)
            ("v1.5.8", "unknown"),  # Running version can't be identified
            ("nightly", "1.5.8"),  # Tag isn't a version
        ],
    )
    def test_not_newer(self, latest, current):
        assert not updates.is_newer(latest, current)


class TestDetectInstallKind:
    @pytest.fixture(autouse=True)
    def plain_python(self, monkeypatch, tmp_path):
        monkeypatch.delenv("APPIMAGE", raising=False)
        monkeypatch.delenv("APPDIR", raising=False)
        monkeypatch.delattr(sys, "frozen", raising=False)
        # PACKAGE_MARKER and PACKAGED_EXECUTABLE are module constants naming real system
        # paths; point them under tmp_path so tests never read the host's files.
        monkeypatch.setattr(updates, "PACKAGE_MARKER", str(tmp_path / "package"))
        monkeypatch.setattr(updates, "PACKAGED_EXECUTABLE", str(tmp_path / "kvm-gui"))

    @pytest.fixture
    def packaged_linux(self, monkeypatch, tmp_path):
        """A frozen build running as the packaged executable on Linux."""
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "platform", "linux")
        (tmp_path / "kvm-gui").touch()
        monkeypatch.setattr(sys, "executable", str(tmp_path / "kvm-gui"))
        return tmp_path / "package"

    def test_python_package(self):
        assert updates.detect_install_kind() is InstallKind.PYTHON_PACKAGE

    @pytest.mark.parametrize("system", ["darwin", "win32"])
    def test_frozen(self, monkeypatch, system):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "platform", system)
        assert updates.detect_install_kind() is InstallKind.FROZEN

    @pytest.mark.parametrize("marker, kind", [("deb\n", InstallKind.DEB), ("rpm", InstallKind.RPM)])
    def test_linux_package_marker(self, packaged_linux, marker, kind):
        packaged_linux.write_text(marker)
        assert updates.detect_install_kind() is kind

    def test_linux_without_marker_is_unpackaged(self, packaged_linux):
        assert updates.detect_install_kind() is InstallKind.FROZEN

    def test_linux_unknown_marker_is_unpackaged(self, packaged_linux):
        packaged_linux.write_text("snap\n")
        assert updates.detect_install_kind() is InstallKind.FROZEN

    def test_marker_ignored_for_other_executable(self, packaged_linux, monkeypatch, tmp_path):
        # A separately downloaded binary on a machine that also has the .deb installed
        packaged_linux.write_text("deb\n")
        monkeypatch.setattr(sys, "executable", str(tmp_path / "Downloads" / "kvm-gui"))
        assert updates.detect_install_kind() is InstallKind.FROZEN

    def test_marker_not_text_is_unpackaged(self, packaged_linux):
        packaged_linux.write_bytes(b"\xff\xfe\x00deb")
        assert updates.detect_install_kind() is InstallKind.FROZEN

    @pytest.fixture
    def appimage_env(self, monkeypatch, tmp_path):
        """$APPIMAGE and $APPDIR as the AppImage runtime sets them; returns the mount point."""
        appdir = tmp_path / ".mount_KVM-Seabc123"
        (appdir / "usr" / "bin").mkdir(parents=True)
        monkeypatch.setenv("APPIMAGE", "/home/user/KVM-Serial-v1.6.0-Linux-x86_64.AppImage")
        monkeypatch.setenv("APPDIR", str(appdir))
        monkeypatch.setattr(sys, "platform", "linux")
        return appdir

    def test_appimage(self, appimage_env, monkeypatch):
        # The AppImage wraps a PyInstaller build, so sys.frozen is set too
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(appimage_env / "usr" / "bin" / "kvm-gui"))
        assert updates.detect_install_kind() is InstallKind.APPIMAGE

    def test_inherited_appimage_env_ignored_for_package(self, appimage_env, packaged_linux):
        # The .deb's kvm-gui started from another AppImage's terminal inherits its variables
        packaged_linux.write_text("deb\n")
        assert updates.detect_install_kind() is InstallKind.DEB

    def test_inherited_appimage_env_ignored_for_python_package(self, appimage_env):
        assert updates.detect_install_kind() is InstallKind.PYTHON_PACKAGE

    def test_appimage_without_appdir_is_not_trusted(self, appimage_env, monkeypatch):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(appimage_env / "usr" / "bin" / "kvm-gui"))
        monkeypatch.delenv("APPDIR")
        assert updates.detect_install_kind() is InstallKind.FROZEN

    def test_appdir_prefix_is_not_containment(self, appimage_env, monkeypatch, tmp_path):
        # /tmp/.mount_X-other is not inside /tmp/.mount_X, despite sharing a string prefix
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(appimage_env) + "-other/usr/bin/kvm-gui")
        assert updates.detect_install_kind() is InstallKind.FROZEN


class TestParseRelease:
    def test_parses_github_response(self):
        release = _parse(RELEASE_JSON)
        assert release.tag == "v1.6.0"
        assert release.html_url == RELEASE_JSON["html_url"]
        assert len(release.assets) == 7
        assert release.assets["KVM-Serial-v1.6.0-Windows-x86_64.exe"] == (
            _DL + "KVM-Serial-v1.6.0-Windows-x86_64.exe"
        )

    @pytest.mark.parametrize(
        "data",
        [
            None,
            [],
            "v1.5.8",
            {},
            {"tag_name": "v1.5.8"},  # No release URL
            {"html_url": RELEASE_JSON["html_url"]},  # No tag
            {"tag_name": "", "html_url": RELEASE_JSON["html_url"]},
            {"tag_name": 158, "html_url": RELEASE_JSON["html_url"]},
            # The GUI opens release_url, so only https is accepted
            {"tag_name": "v1.6.0", "html_url": "http://github.com/sjmf/kvm-serial/releases"},
            {"tag_name": "v1.6.0", "html_url": "file:///etc/passwd"},
            {"tag_name": "v1.6.0", "html_url": "javascript:alert(1)"},
            {"tag_name": "v1.6.0", "html_url": "https:///no-host"},
            # The API's error body, e.g. when rate limited
            {"message": "API rate limit exceeded", "documentation_url": "https://docs.github.com"},
        ],
    )
    def test_malformed_returns_none(self, data):
        assert updates.parse_release(data) is None

    def test_release_info_is_hashable(self):
        # Frozen, with the assets dict excluded from the hash
        release = _parse(RELEASE_JSON)
        assert hash(release) == hash(_parse(RELEASE_JSON))
        assert release in {release}

    def test_missing_assets_gives_empty_dict(self):
        data = {"tag_name": "v1.5.8", "html_url": RELEASE_JSON["html_url"]}
        assert _parse(data).assets == {}

    def test_malformed_assets_skipped(self):
        data = dict(
            RELEASE_JSON,
            assets=[
                "not a dict",
                {"name": "no-url.dmg"},
                {"browser_download_url": _DL + "no-name"},
                {"name": "http.exe", "browser_download_url": "http://example.com/http.exe"},
                {"name": "file.exe", "browser_download_url": "file:///tmp/file.exe"},
                {"name": "ok.exe", "browser_download_url": _DL + "ok.exe"},
            ],
        )
        assert _parse(data).assets == {"ok.exe": _DL + "ok.exe"}


class TestAssetSuffix:
    @pytest.mark.parametrize(
        "kind, system, machine, suffix",
        [
            (InstallKind.FROZEN, "darwin", "arm64", "-macOS-arm64.dmg"),
            (InstallKind.FROZEN, "darwin", "x86_64", "-macOS-x86_64.dmg"),  # Intel or Rosetta
            (InstallKind.FROZEN, "win32", "AMD64", "-Windows-x86_64.exe"),
            (InstallKind.FROZEN, "win32", "ARM64", "-Windows-arm64.exe"),
            (InstallKind.DEB, "linux", "x86_64", "-Linux-x86_64.deb"),
            (InstallKind.DEB, "linux", "aarch64", "-Linux-arm64.deb"),
            (InstallKind.RPM, "linux", "x86_64", "-Linux-x86_64.rpm"),
            (InstallKind.APPIMAGE, "linux", "x86_64", "-Linux-x86_64.AppImage"),
            (InstallKind.APPIMAGE, "linux", "aarch64", "-Linux-arm64.AppImage"),
        ],
    )
    def test_builds_name_from_format(self, kind, system, machine, suffix):
        assert updates.asset_suffix(kind, system, machine) == suffix

    @pytest.mark.parametrize(
        "kind, system, machine",
        [
            (InstallKind.PYTHON_PACKAGE, "darwin", "arm64"),  # Notice only
            (InstallKind.PYTHON_PACKAGE, "linux", "x86_64"),
            (InstallKind.FROZEN, "freebsd14", "amd64"),  # Unrecognised OS
            (InstallKind.DEB, "linux", "riscv64"),  # Unrecognised CPU
            (InstallKind.FROZEN, "linux", "x86_64"),  # Unpackaged Linux binary
            (InstallKind.DEB, "darwin", "arm64"),  # Linux packages are Linux-only
            (InstallKind.APPIMAGE, "darwin", "arm64"),  # AppImage is Linux-only
        ],
    )
    def test_none_when_not_applicable(self, kind, system, machine):
        assert updates.asset_suffix(kind, system, machine) is None


class TestPickAsset:
    @pytest.fixture
    def release(self):
        return _parse(RELEASE_JSON)

    @pytest.mark.parametrize("kind, system, machine, asset", PUBLISHED)
    def test_matches_platform(self, release, kind, system, machine, asset):
        assert updates.pick_asset(release, kind, system, machine) == _DL + asset

    @pytest.mark.parametrize(
        "kind, system, machine",
        [
            (InstallKind.PYTHON_PACKAGE, "darwin", "arm64"),  # Notice only
            (InstallKind.DEB, "linux", "aarch64"),  # No ARM Linux build in this release
            (InstallKind.RPM, "linux", "aarch64"),  # No ARM rpm in this release
            (InstallKind.APPIMAGE, "linux", "aarch64"),
            (InstallKind.FROZEN, "freebsd14", "amd64"),  # No build for this OS
        ],
    )
    def test_no_asset_for_install(self, release, kind, system, machine):
        assert updates.pick_asset(release, kind, system, machine) is None

    def test_exact_name_preferred_over_same_ending(self):
        # A stray file with the same ending, uploaded first, isn't offered
        stray = "KVM-Serial-v1.5.8-macOS-arm64.dmg"
        real = "KVM-Serial-v1.6.0-macOS-arm64.dmg"
        data = dict(
            RELEASE_JSON,
            assets=[{"name": n, "browser_download_url": _DL + n} for n in (stray, real)],
        )
        release = _parse(data)
        assert updates.pick_asset(release, InstallKind.FROZEN, "darwin", "arm64") == _DL + real

    @pytest.mark.parametrize(
        "name",
        [
            "KVM-Serial-1.6.0-macOS-arm64.dmg",  # Version spelled differently from the tag
            "KVM-Serial-v1.5.8-macOS-arm64.dmg",  # Only an old build (this platform's failed)
        ],
    )
    def test_same_ending_without_exact_name_not_offered(self, name):
        # Without the exact name, the release page is offered rather than a guess
        data = dict(RELEASE_JSON, assets=[{"name": name, "browser_download_url": _DL + name}])
        release = _parse(data)
        assert updates.pick_asset(release, InstallKind.FROZEN, "darwin", "arm64") is None

    def test_new_build_following_format_is_found(self):
        # A future release adding an ARM Linux AppImage needs no code change
        name = "KVM-Serial-v1.7.0-Linux-arm64.AppImage"
        data = dict(
            RELEASE_JSON,
            tag_name="v1.7.0",
            assets=[{"name": name, "browser_download_url": _DL + name}],
        )
        release = _parse(data)
        assert updates.pick_asset(release, InstallKind.APPIMAGE, "linux", "aarch64") == _DL + name

    def test_binaries_not_uploaded_yet(self):
        # build-binaries.yml uploads after the release is created
        release = _parse(dict(RELEASE_JSON, assets=[]))
        assert updates.pick_asset(release, InstallKind.FROZEN, "win32", "AMD64") is None


class TestFindUpdate:
    def test_newer_frozen_release(self):
        update = updates.find_update(RELEASE_JSON, CURRENT, InstallKind.FROZEN, "darwin", "arm64")
        assert update == updates.UpdateInfo(
            latest_version="v1.6.0",
            release_url=RELEASE_JSON["html_url"],
            download_url=_DL + "KVM-Serial-v1.6.0-macOS-arm64.dmg",
            install_kind=InstallKind.FROZEN,
        )

    def test_newer_python_package_has_no_download(self):
        update = updates.find_update(RELEASE_JSON, CURRENT, InstallKind.PYTHON_PACKAGE)
        assert update is not None
        assert update.latest_version == "v1.6.0"
        assert update.download_url is None
        assert update.install_kind is InstallKind.PYTHON_PACKAGE

    def test_up_to_date(self):
        assert updates.find_update(RELEASE_JSON, "1.6.0", InstallKind.FROZEN) is None

    def test_unknown_current_version_never_updates(self):
        assert updates.find_update(RELEASE_JSON, "unknown", InstallKind.FROZEN) is None

    def test_malformed_response(self):
        assert updates.find_update({"message": "Not Found"}, CURRENT, InstallKind.FROZEN) is None

    def test_detects_install_kind_when_not_given(self, monkeypatch):
        monkeypatch.delenv("APPIMAGE", raising=False)
        monkeypatch.delattr(sys, "frozen", raising=False)
        update = updates.find_update(RELEASE_JSON, CURRENT)
        assert update is not None
        assert update.install_kind is InstallKind.PYTHON_PACKAGE
