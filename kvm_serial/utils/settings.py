import configparser
import os
import logging
from typing import Dict, Any

# Settings live in a per-user config directory
APP_DIR_NAME = "kvm-serial"
CONFIG_FILENAME = "kvm_settings.ini"
# Set this to use a settings file at a specific path instead of the default.
CONFIG_ENV_VAR = "KVM_SERIAL_CONFIG"


def default_config_dir() -> str:
    """
    Return the per-user config directory for kvm-serial:
    ~/.config/kvm-serial on Linux (honours XDG_CONFIG_HOME),
    ~/Library/Preferences/kvm-serial on macOS, %LOCALAPPDATA%\\kvm-serial on Windows.
    """
    # Imported here so the headless code paths that use this module don't need Qt.
    from PyQt5.QtCore import QStandardPaths

    # GenericConfigLocation doesn't depend on QCoreApplication's application or
    # organisation name, so the path is the same whether or not they are set.
    base = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
    if not base:
        base = os.path.expanduser("~")
    return os.path.join(base, APP_DIR_NAME)


def config_file_path() -> str:
    """
    Return the path of the settings file, creating its directory if needed.

    Uses $KVM_SERIAL_CONFIG when set, otherwise kvm_settings.ini in default_config_dir().

    Raises OSError if the config directory can't be created; the caller decides
    what to fall back to.
    """
    override = os.environ.get(CONFIG_ENV_VAR)
    if override:
        return os.path.abspath(os.path.expanduser(override))

    config_dir = default_config_dir()
    path = os.path.join(config_dir, CONFIG_FILENAME)
    os.makedirs(config_dir, exist_ok=True)
    return path


def load_settings(
    config_file: str, section: str, defaults: Dict[str, Any] | None = None
) -> Dict[str, Any]:
    """
    Load settings from an INI file. Returns a dict of settings for the given section.
    If the file or section does not exist, returns defaults (if provided) or empty dict.
    """
    config = configparser.ConfigParser()
    if not os.path.exists(config_file):
        return defaults.copy() if defaults is not None else {}
    config.read(config_file)
    if section not in config:
        return defaults.copy() if defaults is not None else {}
    settings = dict(config[section])
    # Overlay defaults for missing keys
    if defaults is not None:
        for k, v in defaults.items():
            settings.setdefault(k, v)
    logging.info(f"Settings loaded from {config_file} [{section}]")
    return settings


def save_settings(config_file: str, section: str, settings: Dict[str, Any]) -> None:
    """
    Save settings to an INI file under the given section.
    """
    config = configparser.ConfigParser()
    if os.path.exists(config_file):
        config.read(config_file)
    config[section] = {k: str(v) for k, v in settings.items()}
    with open(config_file, "w") as f:
        config.write(f)
    logging.info(f"Settings saved to {config_file} [{section}]")
