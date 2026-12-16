#!/usr/bin/env bash
# Build a Debian package (.deb) around the PyInstaller kvm-gui binary.
#
# Usage:
#   scripts/build-deb.sh <path/to/kvm-gui> <output.deb> [version]
#
# version defaults to [project].version in pyproject.toml. Run from the repo
# root after `pyinstaller kvm-gui.spec`.
#
# The binary deliberately does not bundle GStreamer, glib, fontconfig or
# freetype (see kvm-gui.spec), so they are declared as dependencies here and
# come from the host's apt repositories.
set -euo pipefail

BIN=${1:?usage: build-deb.sh <kvm-gui binary> <output.deb> [version]}
OUT=${2:?usage: build-deb.sh <kvm-gui binary> <output.deb> [version]}
VERSION=${3:-$(python3 -c "import toml; print(toml.load('pyproject.toml')['project']['version'])")}
VERSION=${VERSION#v}  # accept tag names such as v1.5.7
# PEP 440 pre-releases (1.6.0rc1, 1.6.0b2) sort after the final release in dpkg and rpm,
# so apt/dnf wouldn't upgrade an rc to its final. Both sort "~" before everything, so use
# 1.6.0~rc1, which sorts before 1.6.0.
VERSION=$(printf '%s' "$VERSION" | sed -E 's/^([0-9][0-9.]*[0-9])\.?(a|b|rc)([0-9]+)$/\1~\2\3/')

ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT
chmod 755 "$ROOT"  # mktemp creates 0700; the package root must be 0755

install -Dm755 "$BIN" "$ROOT/usr/bin/kvm-gui"
# The icon is 1024x1024, larger than the hicolor theme's sized directories,
# so install it to the pixmaps fallback location that desktops always search.
install -Dm644 kvm_serial/assets/icon.png "$ROOT/usr/share/pixmaps/kvm-serial.png"
install -Dm644 LICENSE.md "$ROOT/usr/share/doc/kvm-serial/copyright"
# Marks this copy as installed from the .deb, so the in-app update checker offers the
# .deb rather than another Linux package (PACKAGE_MARKER in kvm_serial/utils/updates.py).
install -d "$ROOT/usr/share/kvm-serial"
printf 'deb\n' > "$ROOT/usr/share/kvm-serial/package"
chmod 644 "$ROOT/usr/share/kvm-serial/package"

install -d "$ROOT/usr/share/applications"
cat > "$ROOT/usr/share/applications/kvm-serial.desktop" << 'EOF'
[Desktop Entry]
Type=Application
Name=KVM Serial
Comment=Control remote machines via serial KVM devices
Exec=kvm-gui
Icon=kvm-serial
Categories=Utility;RemoteAccess;
Terminal=false
EOF
chmod 644 "$ROOT/usr/share/applications/kvm-serial.desktop"

# Camera capture needs GStreamer's camerabin element, which is in
# gstreamer1.0-plugins-bad up to Ubuntu 24.04 and gstreamer1.0-plugins-extra
# from Ubuntu 26.04. apt tries the alternatives in order, so list -extra first.
# glib is libglib2.0-0t64 since the 64-bit time_t transition (Ubuntu 24.04,
# Debian 13), libglib2.0-0 before it.
install -d "$ROOT/DEBIAN"
cat > "$ROOT/DEBIAN/control" << EOF
Package: kvm-serial
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: amd64
Maintainer: Samantha Finnigan <1038320+sjmf@users.noreply.github.com>
Homepage: https://github.com/sjmf/kvm-serial
Installed-Size: $(du -sk "$ROOT/usr" | cut -f1)
Depends: libglib2.0-0t64 | libglib2.0-0,
 libgstreamer1.0-0,
 libgstreamer-plugins-base1.0-0,
 gstreamer1.0-plugins-good,
 gstreamer1.0-plugins-extra | gstreamer1.0-plugins-bad,
 libpulse0,
 libpulse-mainloop-glib0,
 libfontconfig1,
 libfreetype6,
 libgl1,
 libegl1
Description: Software KVM for UART-to-USB-HID bridge chips
 Captures local keyboard and mouse input and sends it over serial to a
 CH9329 or CH9350L chip, which emulates USB HID devices on the remote
 machine. A video capture card provides the remote screen.
 .
 Serial port access needs membership of the dialout group, and capture
 cards need the video group.
EOF

dpkg-deb --root-owner-group --build "$ROOT" "$OUT"
