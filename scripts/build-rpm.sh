#!/usr/bin/env bash
# Build an RPM package around the PyInstaller kvm-gui binary.
#
# Usage:
#   scripts/build-rpm.sh <path/to/kvm-gui> <output.rpm> [version]
#
# version defaults to [project].version in pyproject.toml. Run from the repo
# root after `pyinstaller kvm-gui.spec`. Needs rpmbuild (the `rpm` package on
# Debian/Ubuntu, `rpm-build` on Fedora).
#
# Like the .deb, the binary deliberately does not bundle GStreamer, glib,
# fontconfig or freetype (see kvm-gui.spec), so they are declared as
# dependencies and come from the host's repositories.
set -euo pipefail

BIN=${1:?usage: build-rpm.sh <kvm-gui binary> <output.rpm> [version]}
OUT=${2:?usage: build-rpm.sh <kvm-gui binary> <output.rpm> [version]}
VERSION=${3:-$(python3 -c "import toml; print(toml.load('pyproject.toml')['project']['version'])")}
VERSION=${VERSION#v}  # accept tag names such as v1.5.7
# PEP 440 pre-releases (1.6.0rc1, 1.6.0b2) sort after the final release in dpkg and rpm,
# so apt/dnf wouldn't upgrade an rc to its final. Both sort "~" before everything, so use
# 1.6.0~rc1, which sorts before 1.6.0.
VERSION=$(printf '%s' "$VERSION" | sed -E 's/^([0-9][0-9.]*[0-9])\.?(a|b|rc)([0-9]+)$/\1~\2\3/')
ARCH=$(uname -m)
# Date for the %changelog entry. Fedora's rpmbuild derives SOURCE_DATE_EPOCH from the
# latest entry and warns if %changelog is empty. Honour SOURCE_DATE_EPOCH if a build sets it.
CHANGELOG_DATE=$(LC_ALL=C date -u -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" '+%a %b %d %Y')

TOPDIR=$(mktemp -d)
trap 'rm -rf "$TOPDIR"' EXIT
STAGE="$TOPDIR/stage"

install -Dm755 "$BIN" "$STAGE/usr/bin/kvm-gui"
# The icon is 1024x1024, larger than the hicolor theme's sized directories,
# so install it to the pixmaps fallback location that desktops always search.
install -Dm644 kvm_serial/assets/icon.png "$STAGE/usr/share/pixmaps/kvm-serial.png"
install -Dm644 LICENSE.md "$STAGE/usr/share/licenses/kvm-serial/LICENSE.md"
# Marks this copy as installed from the .rpm, so the in-app update checker offers the
# .rpm rather than another Linux package (PACKAGE_MARKER in kvm_serial/utils/updates.py).
install -d "$STAGE/usr/share/kvm-serial"
printf 'rpm\n' > "$STAGE/usr/share/kvm-serial/package"
chmod 644 "$STAGE/usr/share/kvm-serial/package"

install -d "$STAGE/usr/share/applications"
cat > "$STAGE/usr/share/applications/kvm-serial.desktop" << 'EOF'
[Desktop Entry]
Type=Application
Name=KVM Serial
Comment=Control remote machines via serial KVM devices
Exec=kvm-gui
Icon=kvm-serial
Categories=Utility;RemoteAccess;
Terminal=false
EOF
chmod 644 "$STAGE/usr/share/applications/kvm-serial.desktop"

# Shared libraries are required by soname, which Fedora and openSUSE both
# provide under their own package names. GStreamer plugins aren't libraries,
# so they're required by package name, with Fedora's and openSUSE's names as
# alternatives. Camera capture needs the camerabin element from plugins-bad.
install -d "$TOPDIR/SPECS"
cat > "$TOPDIR/SPECS/kvm-serial.spec" << EOF
Name:           kvm-serial
Version:        ${VERSION}
Release:        1
Summary:        Software KVM for UART-to-USB-HID bridge chips
License:        MIT
URL:            https://github.com/sjmf/kvm-serial
BuildArch:      ${ARCH}

# The binary is a PyInstaller onefile executable with its Python archive
# appended. Stripping it or splitting out debug info would corrupt it.
%global debug_package %{nil}
%global __strip /bin/true
%global __os_install_post %{nil}
%global _build_id_links none
# Dependencies are declared below; don't scan the bundled binary for them.
AutoReqProv:    no

Requires:       libglib-2.0.so.0()(64bit)
Requires:       libgobject-2.0.so.0()(64bit)
Requires:       libgstreamer-1.0.so.0()(64bit)
Requires:       libgstbase-1.0.so.0()(64bit)
Requires:       libgstvideo-1.0.so.0()(64bit)
Requires:       libgstaudio-1.0.so.0()(64bit)
Requires:       libpulse.so.0()(64bit)
Requires:       libpulse-mainloop-glib.so.0()(64bit)
Requires:       libfontconfig.so.1()(64bit)
Requires:       libfreetype.so.6()(64bit)
Requires:       libGL.so.1()(64bit)
Requires:       libEGL.so.1()(64bit)
Requires:       (gstreamer1-plugins-good or gstreamer-plugins-good)
Requires:       (gstreamer1-plugins-bad-free or gstreamer-plugins-bad)

%description
Captures local keyboard and mouse input and sends it over serial to a
CH9329 or CH9350L chip, which emulates USB HID devices on the remote
machine. A video capture card provides the remote screen.

Serial port access needs membership of the dialout group, and capture
cards need the video group.

%install
cp -a "${STAGE}/." %{buildroot}/

%files
/usr/bin/kvm-gui
/usr/share/applications/kvm-serial.desktop
/usr/share/pixmaps/kvm-serial.png
%dir /usr/share/kvm-serial
/usr/share/kvm-serial/package
%license /usr/share/licenses/kvm-serial/LICENSE.md

%changelog
* ${CHANGELOG_DATE} Samantha Finnigan <1038320+sjmf@users.noreply.github.com> - ${VERSION}-1
- Release ${VERSION}; see https://github.com/sjmf/kvm-serial/releases
EOF

rpmbuild --quiet -bb \
  --define "_topdir $TOPDIR" \
  --define "_rpmdir $TOPDIR/RPMS" \
  "$TOPDIR/SPECS/kvm-serial.spec"

cp "$TOPDIR/RPMS/${ARCH}/kvm-serial-${VERSION}-1.${ARCH}.rpm" "$OUT"
