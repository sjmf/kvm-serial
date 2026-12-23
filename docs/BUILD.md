# Build Notes for KVM Serial

This document provides quick reference for building executables locally.

## Prerequisites

- Python 3.10+
- All dependencies from `requirements.txt` installed
- Development dependencies (includes PyInstaller):
    - Using pip: `pip install -e ".[dev]"`

## Building Locally

### macOS

```bash
# Activate your virtual environment
source .venv/bin/activate  # or conda activate ch9329

# Build the application
pyinstaller kvm-gui.spec

# Sign with ad-hoc signature (required for proper permissions handling)
codesign --force --deep --sign - --entitlements assets/entitlements.plist "dist/KVM Serial.app"

# Verify signature
codesign --verify --verbose "dist/KVM Serial.app"

# Output location:
# - dist/KVM Serial.app (macOS application bundle)
```

**Note:** Ad-hoc signing (using `-` as identity) is sufficient for local testing and allows the app to properly request camera permissions. For distribution, you'll need a proper Apple Developer certificate.

### Windows

```bash
# Activate your virtual environment
.venv\Scripts\activate

# Build the application
pyinstaller kvm-gui.spec

# Output location:
# - dist\kvm-gui.exe (Windows executable)
```

### Linux

```bash
# Activate your virtual environment
source .venv/bin/activate

# Build the application
pyinstaller kvm-gui.spec

# Output location:
# - dist/kvm-gui (Linux executable)
```

## Testing the Build

### macOS

```bash
# Run the built application
open "dist/KVM Serial.app"

# Or from command line
./dist/KVM\ Serial.app/Contents/MacOS/kvm-gui
```

### Windows

```bash
# Run the executable
dist\kvm-gui.exe
```

### Linux

```bash
# Make executable (if needed)
chmod +x dist/kvm-gui

# Run it
./dist/kvm-gui
```

## Build Configuration

The build is configured in `kvm-gui.spec`:

- **Build mode**:
    - macOS: onedir mode (required for PyInstaller 7.0+)
    - Windows/Linux: onefile mode for simpler distribution
- **Icons**: Platform-specific icons from `assets/` directory
- **Hidden imports**: Explicitly includes PyQt5 (with QtMultimedia), serial, pynput, screeninfo, toml, truststore and the `kvm_serial` modules
- **Excludes**: Removes tkinter, matplotlib, scipy, pandas to reduce size
- **Console**: Disabled (GUI application)
- **macOS**:
    - Creates .app bundle with Info.plist for camera/input permissions
    - Includes entitlements file (`assets/entitlements.plist`) for:
        - Camera access
        - PyInstaller runtime compatibility (JIT, unsigned memory, library loading)

## Troubleshooting

### Missing modules error

If you get "ModuleNotFoundError" when running the built executable:

1. Add the missing module to `hiddenimports` in `kvm-gui.spec`
2. Rebuild with `pyinstaller kvm-gui.spec`

### Icon not showing

- Verify icon files exist in `assets/` directory
- Check `icon` parameter in spec file points to correct file

### Application won't start

- Run from terminal to see error messages
- Check that all dependencies are installed in your build environment

### macOS: App hangs on permission prompt

If the macOS app hangs when requesting camera access:

1. The app likely wasn't code signed with entitlements
2. Rebuild and sign the app:

    ```bash
    pyinstaller kvm-gui.spec
    codesign --force --deep --sign - --entitlements assets/entitlements.plist "dist/KVM Serial.app"
    ```

3. If permissions were previously denied, reset them:

    ```bash
    tccutil reset Camera dev.finnigan.kvm-serial
    ```

**Why this happens:** macOS requires apps to be code signed (even with ad-hoc signatures) to properly handle permission dialogs. Without signing, the permission callback system can fail, causing hangs.

### Size too large

The one-file executable will be 150-300MB due to:

- PyQt5 (GUI framework, and QtMultimedia for video capture)
- Python runtime

This is normal for PyInstaller builds with these dependencies.

## CI/CD Builds

Automated builds are handled by GitHub Actions:

- Workflow: `.github/workflows/build-binaries.yml`
- Triggers: On version tags (`v*`) or manual dispatch
- Platforms: macOS, Windows, and Linux
- Build artifacts, named `KVM-Serial-{version}-{platform}-{arch}.{ext}`:
    - macOS: `KVM-Serial-{version}-macOS-arm64.dmg` and `KVM-Serial-{version}-macOS-x86_64.dmg` (ad-hoc signed)
    - Windows: `KVM-Serial-{version}-Windows-x86_64.exe`
    - Linux: `KVM-Serial-{version}-Linux-x86_64.AppImage`, `.deb` and `.rpm`
    - `SHA256SUMS`: checksums of the files above
- Artifacts: Automatically attached to GitHub releases
- The in-app update checker builds the file name it expects from this naming format, so
  installed copies rely on it: don't rename the assets (see the comment at the top of
  `build-binaries.yml`)

### Code Signing Status

- **macOS**: Ad-hoc signed in CI (sufficient for testing, not for distribution). Distribution
  signing and notarization need an Apple Developer ID ($99/year), which SignPath can't provide.
- **Windows**: Authenticode-signed through [SignPath Foundation](https://signpath.org), which
  provides free certificates to open source projects. The signature names SignPath Foundation as
  publisher. See [Code signing policy](CODE_SIGNING.md).
- **Linux**: AppImage format doesn't require signing

Windows signing runs in `build-binaries.yml`, after PyInstaller:

1. The unsigned exe is uploaded as the workflow artifact `unsigned-Windows-x86_64`.
2. `signpath/github-action-submit-signing-request` submits it to SignPath, which signs it as
   `.signpath/artifact-configuration.xml` describes. SignPath keeps its own copy of that file:
   after changing it, upload the new version to the SignPath project.
3. The signed exe replaces the unsigned one in `dist/`, and its signature is checked.

Builds for a tag use the `release-signing` policy, which waits (up to an hour) for an approver to
approve the request in SignPath. Builds without a tag use `test-signing`, which signs at once
with a self-signed test certificate, so Windows won't trust those builds. The signing steps are
skipped when the `SIGNPATH_ORGANIZATION_ID` repository variable isn't set, as in forks. They also
need the `SIGNPATH_API_TOKEN` secret, the API token of the SignPath CI user.

SignPath checks that the exe's product name is `KVM Serial` and its product version is the
`pyproject.toml` version. `kvm-gui.spec` embeds both in the exe's version resource.

See `.github/workflows/README.md` for detailed workflow documentation.
