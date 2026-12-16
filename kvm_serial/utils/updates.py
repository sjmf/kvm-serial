"""
Update-check logic: decide whether a newer release exists and which download suits this install.

This module does no network I/O and doesn't use Qt. The GUI fetches RELEASES_API_URL and passes
the decoded JSON to find_update().
"""

import os
import platform
import re
import sys
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional, TypeGuard
from urllib.parse import urlparse

# Source of truth for the latest release. GitHub rather than PyPI because PyPI doesn't host the
# binaries. The "latest" endpoint excludes drafts and pre-releases.
# If the project moves: installed copies keep querying this URL, and an archived repo keeps
# answering with its last release. Publish a final release here whose notes point to the new
# home, so every older copy is told where to go.
RELEASES_API_URL = "https://api.github.com/repos/sjmf/kvm-serial/releases/latest"

# Leading dotted-numeric part of a version or tag: "v1.5.8" -> "1.5.8", "1.6.0+test" -> "1.6.0"
_VERSION_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)")

# Release assets are named KVM-Serial-${VERSION}-${PLATFORM}-${ARCH}.${EXT} by
# .github/workflows/build-binaries.yml (its "Set asset name" step and build matrix), and
# asset_suffix() builds the expected ending from these tables. Keep the two in step by hand.
# Installed copies keep using this format, so changing it degrades them to the release-page
# link; adding a build that follows it (e.g. Linux-arm64) is picked up with no code change.

# sys.platform -> PLATFORM. Python 3 always reports "linux" on Linux ("linux2" was Python 2).
_PLATFORMS = {"darwin": "macOS", "win32": "Windows", "linux": "Linux"}

# Lowercased platform.machine() -> ARCH. One spelling per CPU: "x86_64" on Linux and macOS
# (Intel Macs, and Intel builds under Rosetta), "AMD64" on Windows; "arm64" on macOS and
# Windows, "aarch64" on Linux.
_ARCHES = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}

# InstallKind -> EXT, with the PLATFORM each applies to. A FROZEN build is a .dmg on macOS and
# an .exe on Windows; on Linux the package kind decides it.
_EXTS = {
    "APPIMAGE": {"Linux": "AppImage"},
    "DEB": {"Linux": "deb"},
    "RPM": {"Linux": "rpm"},
    "FROZEN": {"macOS": "dmg", "Windows": "exe"},
}

# Written by the Linux packages (scripts/build-deb.sh, scripts/build-rpm.sh) to say which
# package this copy came from: "deb" or "rpm". Only trusted when the running executable is
# the packaged one, so a separately downloaded binary on the same machine isn't mistaken for
# the package.
PACKAGE_MARKER = "/usr/share/kvm-serial/package"
PACKAGED_EXECUTABLE = "/usr/bin/kvm-gui"


class InstallKind(Enum):
    """How this copy of kvm-serial was installed, which decides what to offer."""

    APPIMAGE = "appimage"  # Linux AppImage
    DEB = "deb"  # Linux .deb (PACKAGE_MARKER says "deb")
    RPM = "rpm"  # Linux .rpm (PACKAGE_MARKER says "rpm")
    # Other PyInstaller builds: macOS .app, Windows .exe, or an unpackaged Linux binary, which
    # has no matching download and gets the release page instead
    FROZEN = "frozen"
    PYTHON_PACKAGE = "python-package"  # pip, uv, conda, ...: notice only


@dataclass(frozen=True)
class ReleaseInfo:
    tag: str
    html_url: str
    # Asset file name -> download URL. Excluded from the hash (a dict isn't hashable), so a
    # frozen ReleaseInfo can still be hashed, by tag and html_url.
    assets: dict[str, str] = field(hash=False)


@dataclass(frozen=True)
class UpdateInfo:
    """A newer release, and how to get it for this install."""

    latest_version: str  # Release tag, e.g. "v1.6.0"
    release_url: str  # Release page with notes
    # Direct download for this platform, or None (a Python package, or no matching asset).
    # Fall back to release_url when None.
    download_url: Optional[str]
    install_kind: InstallKind


def parse_version(text: str) -> Optional[tuple[int, ...]]:
    """
    Parse the numeric part of a version or tag into a comparable tuple.

    Trailing zero components are dropped so "1.6" and "1.6.0" compare equal. Anything after the
    numeric part (a "+local" label, "rc1", ...) is ignored. Returns None if there is no leading
    number, e.g. for "unknown".
    """
    match = _VERSION_RE.match(text.strip()) if isinstance(text, str) else None
    if match is None:
        return None
    parts = [int(p) for p in match.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    """True if latest is a higher version than current. False if either can't be parsed."""
    latest_v = parse_version(latest)
    current_v = parse_version(current)
    if latest_v is None or current_v is None:
        return False
    return latest_v > current_v


def detect_install_kind() -> InstallKind:
    """Work out how the running copy was installed."""
    if not getattr(sys, "frozen", False):
        return InstallKind.PYTHON_PACKAGE
    if _running_from_appimage():
        return InstallKind.APPIMAGE
    if sys.platform == "linux":
        package = _read_package_marker()
        if package is not None:
            return package
    return InstallKind.FROZEN


def _running_from_appimage() -> bool:
    """
    True if the running executable is inside a mounted AppImage.

    The AppImage runtime sets $APPIMAGE (the image's path) and $APPDIR (its mount point).
    Child processes inherit both, so a copy started from inside another AppImage (an AppImage
    terminal or editor) sees them too; only trust them if sys.executable is under $APPDIR.
    """
    appdir = os.environ.get("APPDIR")
    if not os.environ.get("APPIMAGE") or not appdir:
        return False
    executable = os.path.realpath(sys.executable)
    appdir = os.path.realpath(appdir)
    return os.path.commonpath([executable, appdir]) == appdir


def _read_package_marker() -> Optional[InstallKind]:
    """InstallKind.DEB or RPM from PACKAGE_MARKER, if this is the packaged executable."""
    try:
        if os.path.realpath(sys.executable) != PACKAGED_EXECUTABLE:
            return None
        # errors="replace": a corrupt marker reads as unrecognised rather than raising
        with open(PACKAGE_MARKER, encoding="ascii", errors="replace") as f:
            value = f.read().strip()
    except OSError:
        return None
    # Flatpak/Snap would update via their store: detect $FLATPAK_ID/$SNAP if ever shipped
    return {"deb": InstallKind.DEB, "rpm": InstallKind.RPM}.get(value)


def parse_release(data: Any) -> Optional[ReleaseInfo]:
    """
    Build a ReleaseInfo from the decoded GitHub "latest release" JSON.

    Returns None if the tag or release URL is missing or not https. Malformed asset entries,
    and assets whose download URL isn't https, are skipped. The GUI opens these URLs, so
    nothing else (file:, javascript:, http:) is passed on.
    """
    if not isinstance(data, dict):
        return None
    tag = data.get("tag_name")
    html_url = data.get("html_url")
    if not isinstance(tag, str) or not tag or not _is_https_url(html_url):
        return None

    assets: dict[str, str] = {}
    raw_assets = data.get("assets")
    for asset in raw_assets if isinstance(raw_assets, list) else []:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        url = asset.get("browser_download_url")
        if isinstance(name, str) and _is_https_url(url):
            assets[name] = url
    return ReleaseInfo(tag=tag, html_url=html_url, assets=assets)


def _is_https_url(url: Any) -> TypeGuard[str]:
    """True for a string that is an absolute https URL with a host."""
    if not isinstance(url, str):
        return False
    parsed = urlparse(url)
    return parsed.scheme.lower() == "https" and bool(parsed.netloc)


def asset_suffix(kind: InstallKind, system: str, machine: str) -> Optional[str]:
    """
    Expected ending of the release asset for this install, "-${PLATFORM}-${ARCH}.${EXT}",
    e.g. "-macOS-arm64.dmg". None for a Python package, an unpackaged Linux binary, or an
    unrecognised platform or CPU.

    An Intel build running under Rosetta reports x86_64, so it is offered the Intel build
    it is already using.
    """
    plat = _PLATFORMS.get(system)
    arch = _ARCHES.get(machine.lower())
    if plat is None or arch is None:
        return None
    ext = _EXTS.get(kind.name, {}).get(plat)
    if ext is None:
        return None
    return f"-{plat}-{arch}.{ext}"


def pick_asset(
    release: ReleaseInfo,
    kind: InstallKind,
    system: Optional[str] = None,
    machine: Optional[str] = None,
) -> Optional[str]:
    """
    Return the download URL of the release asset for this install, or None if there isn't one.

    system and machine default to sys.platform and platform.machine().
    """
    suffix = asset_suffix(
        kind,
        sys.platform if system is None else system,
        platform.machine() if machine is None else machine,
    )
    if suffix is None:
        return None
    # Only the exact name build-binaries.yml gives this release's asset. Matching the ending
    # alone could offer a stray file (a re-uploaded old build, a debug build), and an old
    # build would be offered again on every check. No match means the release page instead:
    # the binaries haven't been uploaded yet (build-binaries.yml runs after the release is
    # created), this platform's build failed, or the naming changed.
    return release.assets.get(f"KVM-Serial-{release.tag}{suffix}")


def find_update(
    data: Any,
    current_version: str,
    kind: Optional[InstallKind] = None,
    system: Optional[str] = None,
    machine: Optional[str] = None,
) -> Optional[UpdateInfo]:
    """
    Return an UpdateInfo if the release described by data is newer than current_version.

    Returns None if it isn't newer, if data is malformed, or if current_version can't be
    parsed (e.g. "unknown"), so an unidentifiable build is never told to update.
    """
    release = parse_release(data)
    if release is None or not is_newer(release.tag, current_version):
        return None
    if kind is None:
        kind = detect_install_kind()
    return UpdateInfo(
        latest_version=release.tag,
        release_url=release.html_url,
        download_url=pick_asset(release, kind, system, machine),
        install_kind=kind,
    )
