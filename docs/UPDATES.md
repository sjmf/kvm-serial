### Checking for updates

KVM Serial is able to check for new releases of itself on startup, if desired.

On first launch, the GUI will ask whether to check for a new version each time it starts. If you
agree, it will send one request at startup to GitHub's API (`api.github.com`) for the latest release.

The request includes the app's version in its `User-Agent` header, and nothing else is sent. If a
newer version is available, a notice links to the download for your platform, or for a pip install,
suggests upgrading the package.

Turn this on or off under **Options → Check for Updates on Startup**, or check at any time with
**File → Check for Updates...**. The `kvm-control` command-line script never checks for updates.
