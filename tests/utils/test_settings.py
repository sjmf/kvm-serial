"""Tests for settings file location in kvm_serial/utils/settings.py"""

import os
from unittest.mock import MagicMock, patch

import pytest

from kvm_serial.utils import settings


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    """Point default_config_dir() at a directory under tmp_path, with no env override."""
    config_dir = tmp_path / "config" / "kvm-serial"
    monkeypatch.delenv(settings.CONFIG_ENV_VAR, raising=False)
    monkeypatch.setattr(settings, "default_config_dir", lambda: str(config_dir))
    return config_dir


class TestDefaultConfigDir:
    def test_uses_generic_config_location(self, tmp_path):
        mock_paths = MagicMock()
        mock_paths.writableLocation.return_value = str(tmp_path)
        with patch("PyQt5.QtCore.QStandardPaths", mock_paths):
            result = settings.default_config_dir()
        mock_paths.writableLocation.assert_called_once_with(mock_paths.GenericConfigLocation)
        assert result == os.path.join(str(tmp_path), "kvm-serial")

    def test_falls_back_to_home_when_qt_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        mock_paths = MagicMock()
        mock_paths.writableLocation.return_value = ""
        with patch("PyQt5.QtCore.QStandardPaths", mock_paths):
            result = settings.default_config_dir()
        assert result == os.path.join(str(tmp_path), "kvm-serial")


class TestConfigFilePath:
    def test_creates_config_dir(self, config_dir):
        path = settings.config_file_path()
        assert path == os.path.join(str(config_dir), "kvm_settings.ini")
        assert config_dir.is_dir()
        assert not os.path.exists(path)  # Created on first save, not on lookup

    def test_env_var_overrides_default(self, config_dir, tmp_path, monkeypatch):
        override = tmp_path / "elsewhere.ini"
        monkeypatch.setenv(settings.CONFIG_ENV_VAR, str(override))
        assert settings.config_file_path() == str(override)
        assert not config_dir.exists()

    def test_unwritable_config_dir_raises(self, config_dir):
        with patch("kvm_serial.utils.settings.os.makedirs", side_effect=PermissionError("denied")):
            with pytest.raises(PermissionError):
                settings.config_file_path()

    def test_save_then_load_round_trip(self, config_dir):
        path = settings.config_file_path()
        settings.save_settings(path, "KVM", {"protocol": "ch9350"})
        assert settings.load_settings(path, "KVM") == {"protocol": "ch9350"}
