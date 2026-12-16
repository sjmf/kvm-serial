#!/usr/bin/env bash
# Build an AppImage around the PyInstaller kvm-gui binary.
#
# Usage:
#   scripts/build-appimage.sh <path/to/kvm-gui> <output.AppImage>
#
# Run from the repo root after `pyinstaller kvm-gui.spec`. Needs appimagetool:
# set APPIMAGETOOL to its path, or put appimagetool-${ARCH}.AppImage in the
# current directory (build-binaries.yml downloads and caches it there). ARCH
# defaults to `uname -m` and is passed on to appimagetool.
set -euo pipefail

BIN=${1:?usage: build-appimage.sh <kvm-gui binary> <output.AppImage>}
OUT=${2:?usage: build-appimage.sh <kvm-gui binary> <output.AppImage>}
export ARCH=${ARCH:-$(uname -m)}
APPIMAGETOOL=${APPIMAGETOOL:-./appimagetool-${ARCH}.AppImage}

if [ ! -x "$APPIMAGETOOL" ]; then
  echo "appimagetool not found or not executable at $APPIMAGETOOL" >&2
  echo "Download it from https://github.com/AppImage/AppImageKit/releases/tag/continuous" >&2
  exit 1
fi

APPDIR=$(mktemp -d)
trap 'rm -rf "$APPDIR"' EXIT

mkdir -p "$APPDIR/usr/bin"
mkdir -p "$APPDIR/usr/share/applications"
mkdir -p "$APPDIR/usr/share/icons/hicolor/256x256/apps"

# Copy executable
cp "$BIN" "$APPDIR/usr/bin/kvm-gui"
chmod 755 "$APPDIR/usr/bin/kvm-gui"

# Copy icon
cp kvm_serial/assets/icon.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/kvm-serial.png"
cp kvm_serial/assets/icon.png "$APPDIR/kvm-serial.png"

# Create .desktop file
cat > "$APPDIR/kvm-serial.desktop" << 'EOF'
[Desktop Entry]
Type=Application
Name=KVM Serial
Comment=Control remote machines via serial KVM devices
Exec=kvm-gui
Icon=kvm-serial
Categories=Utility;RemoteAccess;
Terminal=false
EOF

cp "$APPDIR/kvm-serial.desktop" "$APPDIR/usr/share/applications/"

# Create AppRun script
cat > "$APPDIR/AppRun" << 'EOF'
#!/bin/bash
SELF=$(readlink -f "$0")
HERE=${SELF%/*}
export PATH="${HERE}/usr/bin:${PATH}"
exec "${HERE}/usr/bin/kvm-gui" "$@"
EOF
chmod +x "$APPDIR/AppRun"

# --appimage-extract-and-run lets appimagetool run without FUSE, which CI
# runners and containers usually lack.
"$APPIMAGETOOL" --appimage-extract-and-run "$APPDIR" "$OUT"
chmod +x "$OUT"
