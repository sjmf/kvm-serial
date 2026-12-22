# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for KVM Serial GUI application.
Builds a standalone executable for kvm-gui.

Usage:
    pyinstaller kvm-gui.spec

Platforms:
    - macOS: Creates a .app bundle
    - Windows: Creates a .exe executable
    - Linux: Creates a standalone executable
"""

import sys
import toml
from PyInstaller.utils.hooks import copy_metadata

# Read version from pyproject.toml so it stays in sync
with open('pyproject.toml', 'r') as f:
    VERSION = toml.load(f)['project']['version']

block_cipher = None

APP_NAME = 'KVM Serial'
COPYRIGHT = 'Copyright © 2023-2025 Samantha Finnigan'


def windows_version_info(version):
    """
    Build the Windows version resource (the Details tab in Explorer's file properties).

    Code signing requires the signed exe to carry a product name and version, and the SignPath
    artifact configuration (.signpath/artifact-configuration.xml) checks them. The string
    fields keep the full version (e.g. 1.6.0rc2); the fixed binary fields take four integers,
    so they carry only the release part (1.6.0.0).
    """
    from packaging.version import Version
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    release = (tuple(Version(version).release) + (0, 0, 0, 0))[:4]
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=release, prodvers=release),
        kids=[
            StringFileInfo([
                # 0409 = US English, 04B0 = Unicode (UTF-16)
                StringTable('040904B0', [
                    StringStruct('CompanyName', 'Samantha Finnigan'),
                    StringStruct('FileDescription', APP_NAME),
                    StringStruct('FileVersion', version),
                    StringStruct('InternalName', 'kvm-gui'),
                    StringStruct('LegalCopyright', COPYRIGHT),
                    StringStruct('OriginalFilename', 'kvm-gui.exe'),
                    StringStruct('ProductName', APP_NAME),
                    StringStruct('ProductVersion', version),
                ]),
            ]),
            VarFileInfo([VarStruct('Translation', [0x0409, 0x04B0])]),
        ],
    )

# Hidden imports — modules PyInstaller's static analysis may miss.
hiddenimports = [
    # PyQt5 modules and plugins
    'PyQt5.QtCore',
    'PyQt5.QtGui',
    'PyQt5.QtWidgets',
    'PyQt5.QtMultimedia',
    'PyQt5.QtMultimediaWidgets',
    'PyQt5.sip',

    # Serial communication
    'serial',
    'serial.tools',
    'serial.tools.list_ports',

    # Input capture
    'pynput',
    'pynput.keyboard',
    'pynput.mouse',

    # Other dependencies
    'screeninfo',
    'toml',
    'truststore',  # Update check: HTTPS against the OS certificate store

    # KVM serial modules
    'kvm_serial',
    'kvm_serial.kvm',
    'kvm_serial.backend',
    'kvm_serial.backend.video',
    'kvm_serial.backend.keyboard',
    'kvm_serial.backend.mouse',
    'kvm_serial.backend.implementations',
    'kvm_serial.backend.implementations.qtop',
    'kvm_serial.backend.implementations.mouseop',
    'kvm_serial.utils',
    'kvm_serial.utils.settings',
    'kvm_serial.utils.communication',
    'kvm_serial.utils.version',
    'kvm_serial.utils.updates',
]

# Collect any data files from kvm_serial package
datas = [
    ('assets/icon.ico', 'assets'),
    # The window icon, at the same package-relative path as from source or pip
    ('kvm_serial/assets/icon.png', 'kvm_serial/assets'),
]
# Bundle the kvm-serial dist-info so importlib.metadata.version() works in the frozen
# app (kvm_serial/utils/version.py); pyproject.toml isn't shipped. Needs kvm-serial
# installed in the build environment, as CI does with `pip install -e ".[dev]"`.
datas += copy_metadata('kvm-serial')

a = Analysis(
    ['kvm_serial/kvm.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Exclude unnecessary packages to reduce size
        'tkinter',
        'matplotlib',
        'scipy',
        'pandas',
        'PIL.ImageQt',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

if sys.platform.startswith('linux'):
    # QtMultimedia's GStreamer mediaservice plugins (libgstcamerabin.so etc.) load
    # GStreamer element plugins from the *host* system (/usr/lib/.../gstreamer-1.0),
    # and those link against the host's libgstvideo/libgstaudio. If we bundle the
    # build machine's libgstreamer/libgstbase/glib, they shadow the host copies via
    # LD_LIBRARY_PATH, and a newer host fails with undefined symbols (e.g.
    # gst_context_get_task_pool, g_sort_array). The camerabin plugin then fails to
    # load and QCameraInfo.availableCameras() returns nothing. The forked
    # gst-plugin-scanner inherits the same path and blacklists host plugins in the
    # user's registry cache. Always use the host's copies of these libraries.
    _host_lib_prefixes = (
        'libgst',  # libgstreamer, libgstbase, libgstvideo, libgstaudio, ...
        'libglib-2.0.so',
        'libgobject-2.0.so',
        'libgmodule-2.0.so',
        'libgthread-2.0.so',
        'libgio-2.0.so',
        'libfontconfig.so',
        'libfreetype.so',
    )
    a.binaries = [b for b in a.binaries if not b[0].startswith(_host_lib_prefixes)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Platform-specific build configuration
# macOS: Use onedir mode (recommended and required for PyInstaller 7.0+)
# Windows/Linux: Use onefile mode for simpler distribution
if sys.platform == 'darwin':
    # macOS: onedir mode
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,  # onedir: binaries in separate folder
        name='kvm-gui',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file='assets/entitlements.plist',
        icon='assets/icon.icns',
    )

    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=True,
        upx_exclude=[],
        name='kvm-gui',
    )

    app = BUNDLE(
        coll,
        name='KVM Serial.app',
        icon='assets/icon.icns',
        bundle_identifier='dev.finnigan.kvm-serial',
        info_plist={
            'CFBundleName': 'KVM Serial',
            'CFBundleDisplayName': 'KVM Serial',
            'CFBundleShortVersionString': VERSION,
            'CFBundleVersion': VERSION,
            'NSHumanReadableCopyright': COPYRIGHT,
            'NSHighResolutionCapable': 'True',
            # Camera and input monitoring permissions
            'NSCameraUsageDescription': 'KVM Serial needs camera access to capture video from the remote machine.',
            'NSMicrophoneUsageDescription': 'KVM Serial does not use the microphone.',
            # Accessibility for keyboard/mouse capture
            'NSAppleEventsUsageDescription': 'KVM Serial needs to capture keyboard and mouse events to control the remote machine.',
        },
    )
else:
    # Windows/Linux: onefile mode
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name='kvm-gui',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon='assets/icon.ico' if sys.platform == 'win32' else None,
        # PyInstaller only embeds a version resource on Windows
        version=windows_version_info(VERSION) if sys.platform == 'win32' else None,
    )
