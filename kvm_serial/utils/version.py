"""
Version of the running kvm-serial package.
"""

import logging
import os
from importlib.metadata import PackageNotFoundError, version as _dist_version

DIST_NAME = "kvm-serial"
UNKNOWN_VERSION = "unknown"

# Repository root, where pyproject.toml lives in a source checkout
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def get_version() -> str:
    """
    Return the kvm-serial version string, e.g. "1.5.8".

    Reads the installed distribution's metadata, which pip installs have and PyInstaller
    builds bundle (copy_metadata in kvm-gui.spec). Falls back to pyproject.toml for a
    source checkout that isn't installed, then to "unknown".
    """
    try:
        return _dist_version(DIST_NAME)
    except PackageNotFoundError:
        pass

    pyproject_path = os.path.join(_PROJECT_ROOT, "pyproject.toml")
    try:
        import toml

        with open(pyproject_path, "r") as f:
            return toml.load(f)["project"]["version"]
    except (ImportError, OSError, KeyError, TypeError, ValueError) as e:
        logging.warning(f"Could not determine kvm-serial version: {e}")
        return UNKNOWN_VERSION
