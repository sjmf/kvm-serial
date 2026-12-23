# GitHub Actions Workflows

The CI/CD workflows for the KVM Serial project enable testing of every change
made by contributors and maintainers. They are documented here.

## Workflows

### `test.yml` - Continuous Testing
**Triggers:** Push to any branch that changes `kvm_serial/**` or `tests/**` (not version tags),
pull requests, and calls from `release.yml`
**Purpose:** Run unit tests and code coverage

- **test** runs the full pytest suite on Ubuntu
- **test-windows** runs the Windows-only tests (Raw Input and mouse) on Windows
- Both upload coverage to Codecov, which merges the reports (skipped when `release.yml` calls it)

### `lint.yml` - Code Quality
**Triggers:** Push that changes `kvm_serial/**` or `tests/**`, pull requests
**Purpose:** Enforce code style

- Runs Black code formatter check on `kvm_serial` and `tests`
- Ensures consistent code formatting

### `markdownlint.yml` - Markdown Lint
**Triggers:** Push or pull request that changes any `.md` file or `.pymarkdown.json`
**Purpose:** Check Markdown style

- Runs `pymarkdown` with the rules configured in `.pymarkdown.json`

### `docs.yml` - Documentation Site
**Triggers:** Push to `main` that changes `docs/**`, `mkdocs.yml`, `README.md`, `CONTRIBUTING.md`,
this README or `scripts/generate_docs_index.py`; manual dispatch
**Purpose:** Build the MkDocs site and deploy it to GitHub Pages

- Runs `scripts/generate_docs_index.py`, which copies `README.md`, `CONTRIBUTING.md` and this
  README into `docs/`
- Runs `mkdocs gh-deploy`

### `release.yml` - PyPI Release
**Triggers:** Push to tags matching `v*` (e.g., v1.5.2)
**Purpose:** Publish Python package to PyPI

**Jobs:**

1. **test** - Run full test suite (calls `test.yml`)
2. **build-and-publish** - Build and publish to PyPI using OIDC
3. **create-release** - Create GitHub release with auto-generated notes. Tags ending in a PEP 440
    pre-release suffix (`a`, `b` or `rc` and a number, e.g. `v1.6.0rc1`) become GitHub pre-releases
4. **trigger-binary-builds** - Start `build-binaries.yml` for the tag

### `build-binaries.yml` - Executable Builds
**Triggers:** Manual dispatch only: `release.yml` starts it for each version tag, or run it by hand
**Purpose:** Build platform-specific executables and attach to release

**Jobs:**

1. **build** - One build matrix job per platform, run in parallel (`fail-fast: false`, so one
    failure doesn't cancel the others). Each entry sets `platform` and `arch`, which name every
    file it produces: `KVM-Serial-{version}-{platform}-{arch}.{ext}`.

    | Runner | Platform | Arch | Output |
    |--------|----------|------|--------|
    | `macos-15-intel` | macOS | x86_64 | `.dmg` (ad-hoc signed `.app`) |
    | `macos-latest` | macOS | arm64 | `.dmg` (ad-hoc signed `.app`) |
    | `windows-latest` | Windows | x86_64 | `.exe` (onefile, signed through SignPath) |
    | `ubuntu-latest` | Linux | x86_64 | `.AppImage`, `.deb` and `.rpm` |

    Every entry checks out the tag, installs Python 3.10 and the package, and runs PyInstaller.
    Packaging steps then run only on their OS. On Windows, the exe is signed through SignPath
    Foundation before it is uploaded: tag builds use the `release-signing` policy, which waits
    for manual approval, and other builds use `test-signing`. These steps run only when the
    `SIGNPATH_ORGANIZATION_ID` variable is set (see Code Signing Status in `docs/BUILD.md`).
    Linux packaging is in `scripts/build-appimage.sh`, `scripts/build-deb.sh` and
    `scripts/build-rpm.sh`.

2. **upload-release-assets** - Upload binaries to release (only when a tag is given)
    - Waits for every build to succeed
    - Downloads the `kvm-serial-*` build artifacts (not the unsigned Windows exe)
    - Generates `SHA256SUMS` over them
    - Uploads to the GitHub release created by `release.yml`

## Release Process

When you push a version tag (e.g., `v1.5.2`), the following happens automatically:

```text
Tag pushed: v1.5.2
└─ release.yml
   ├─ 1. Run tests
   ├─ 2. Build Python package and publish to PyPI
   ├─ 3. Create GitHub Release
   └─ 4. Start build-binaries.yml for the tag
         ├─ 1. Build matrix: macOS x86_64, macOS arm64, Windows x86_64, Linux x86_64 (parallel)
         └─ 2. Generate SHA256SUMS and upload binaries to release
```

**Result:** GitHub release with:

- Auto-generated release notes
- macOS: `KVM-Serial-v1.6.0-macOS-arm64.dmg` and `KVM-Serial-v1.6.0-macOS-x86_64.dmg`
- Windows: `KVM-Serial-v1.6.0-Windows-x86_64.exe`
- Linux: `KVM-Serial-v1.6.0-Linux-x86_64.AppImage`, `.deb` and `.rpm`
- `SHA256SUMS`: checksums of the files above

Asset names follow `KVM-Serial-{version}-{platform}-{arch}.{ext}`; see the comment at the top of
`build-binaries.yml`.

## Manual Testing

You can manually trigger the binary builds workflow:

1. Go to Actions → Build Executable Binaries
2. Click "Run workflow"
3. Select branch
4. Leave **tag** empty
5. Click "Run workflow"

With no tag, this builds the selected commit and keeps the binaries as workflow artifacts without
uploading them to a release (useful for testing). Given a tag, it builds that tag and uploads the
binaries to its existing GitHub release.

## Platform-Specific Notes

### macOS
- Uses onedir mode (PyInstaller 7.0 compatible)
- Creates `.app` bundle with all dependencies in `Contents/Frameworks/`
- DMG creation uses `create-dmg` for professional installer
- Includes proper Info.plist with privacy permissions

### Windows
- Uses onefile mode for simpler distribution
- Single `.exe` file with all dependencies embedded
- Icon embedded in executable
- No console window (GUI mode)

### Linux
- Uses onefile mode with AppImage packaging
- Single portable `.AppImage` file that runs on most distros
- Includes PyQt5 system dependencies (xcb, GL, etc.)
- No installation required - just download, chmod +x, and run
- Compatible with Ubuntu, Fedora, Debian, and derivatives

## Build Requirements

Each platform runner has:

- Python 3.10
- The package and its dev dependencies (`pip install -e ".[dev]"`)
- PyInstaller 6.0+ (from dev dependencies)

## Troubleshooting

### Build fails on macOS
- Check if icon files exist in `assets/`
- Verify `kvm_serial/kvm.py` exists
- Check hidden imports in `kvm-gui.spec`

### Build fails on Windows
- Verify `icon.ico` exists
- Check Windows-specific dependencies
- Ensure `console=False` for GUI mode

### Build fails on Linux
- Check PyQt5 system dependencies are installed
- Verify AppImage tools downloaded successfully
- Ensure `icon.png` exists in `kvm_serial/assets/`
- Check AppDir structure creation

### Binaries not attached to release
- Verify `contents: write` permission
- Check artifact upload/download steps
- Ensure tag format matches `v*`

## Security

- PyPI publishing uses OIDC (no API tokens)
- Release creation requires `contents: write` permission
- PyPI publishing and GitHub releases only run for `v*` tags

### Code Signing

- **macOS**: Builds are ad-hoc signed with entitlements for proper permission handling
    - Entitlements file: `assets/entitlements.plist`
    - Signing command: `codesign --force --deep --sign - --entitlements assets/entitlements.plist "dist/KVM Serial.app"`
    - Ad-hoc signatures work for local testing but not for distribution outside GitHub
- **Windows**: Not currently signed (users will see SmartScreen warnings)
- **Linux**: AppImage format doesn't require code signing

For public distribution, proper certificates are recommended:

- macOS: Apple Developer ID certificate ($99/year for notarization)
- Windows: Code signing certificate (~$100-500/year)

## Future Improvements

- [x] Add Linux builds (AppImage) - ✅ Completed
- [ ] Code signing for macOS (requires Apple Developer account)
- [ ] Code signing for Windows (requires certificate)
- [ ] Automated testing of built executables
- [ ] Build size optimization
