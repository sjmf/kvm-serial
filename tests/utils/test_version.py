"""Tests for kvm_serial/utils/version.py"""

import os
import sys
from importlib.metadata import PackageNotFoundError
from unittest.mock import patch

import toml

from kvm_serial.utils import version


def _missing_dist(name):
    raise PackageNotFoundError(name)


# Tests that exercise the pyproject.toml fallback patch version._PROJECT_ROOT to point the
# lookup at tmp_path. It's a private constant, but patching it deliberately isolates the
# fallback from the real repository; patching open() instead would be more fragile.


class TestGetVersion:
    def test_reads_installed_metadata(self):
        with patch.object(version, "_dist_version", return_value="0.0.0+test") as mock_dist:
            assert version.get_version() == "0.0.0+test"
        # The distribution name is the one thing that would break against a real install
        mock_dist.assert_called_once_with("kvm-serial")

    def test_falls_back_to_pyproject_when_not_installed(self):
        with open(os.path.join(version._PROJECT_ROOT, "pyproject.toml")) as f:
            expected = toml.load(f)["project"]["version"]
        with patch.object(version, "_dist_version", side_effect=_missing_dist):
            assert version.get_version() == expected

    def test_unknown_when_no_metadata_or_pyproject(self, tmp_path):
        with (
            patch.object(version, "_dist_version", side_effect=_missing_dist),
            patch.object(version, "_PROJECT_ROOT", str(tmp_path)),
        ):
            assert version.get_version() == version.UNKNOWN_VERSION

    def test_unknown_when_pyproject_has_no_version(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text('[project]\nname = "kvm-serial"\n')
        with (
            patch.object(version, "_dist_version", side_effect=_missing_dist),
            patch.object(version, "_PROJECT_ROOT", str(tmp_path)),
        ):
            assert version.get_version() == version.UNKNOWN_VERSION

    def test_unknown_when_pyproject_is_malformed(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text("[project\n")
        with (
            patch.object(version, "_dist_version", side_effect=_missing_dist),
            patch.object(version, "_PROJECT_ROOT", str(tmp_path)),
        ):
            assert version.get_version() == version.UNKNOWN_VERSION

    def test_unknown_when_toml_unavailable(self):
        # A None entry in sys.modules makes `import toml` raise ImportError
        with (
            patch.object(version, "_dist_version", side_effect=_missing_dist),
            patch.dict(sys.modules, {"toml": None}),
        ):
            assert version.get_version() == version.UNKNOWN_VERSION
