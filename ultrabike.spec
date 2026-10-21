# -*- mode: python ; coding: utf-8 -*-

# PyInstaller spec for UltraBike_Automatizacija (Windows)
#
# Produces a windowed Qt app (no console) and bundles only non-sensitive assets.
# Runtime data (DB/session/settings) is stored per-user in %APPDATA%\UltraBike_Automatizacija
# via Utilities/AppPaths.py so it should NOT be shipped alongside the executable.

from pathlib import Path
import PySide6

block_cipher = None

# PyInstaller provides SPECPATH; __file__ may be undefined depending on how the spec is executed.
ROOT = Path(SPECPATH).resolve() if 'SPECPATH' in globals() else Path.cwd().resolve()

# PySide 6.11 is built against a newer Visual C++ runtime than the Python 3.13
# interpreter on this workstation.  In a one-file build, Python's older root
# VCRUNTIME wins DLL search order over PySide6's private copy and QtCore fails
# with WinError 127.  Put PySide's matching runtime at the bundle root.
_pyside_dir = Path(PySide6.__file__).resolve().parent
_qt_runtime_binaries = [
    (str(_pyside_dir / name), ".")
    for name in (
        "concrt140.dll",
        "msvcp140.dll",
        "msvcp140_1.dll",
        "msvcp140_2.dll",
        "msvcp140_codecvt_ids.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
    )
    if (_pyside_dir / name).is_file()
]

# Non-sensitive runtime resources that must be available in frozen builds
_datas = [
    (str(ROOT / "Assets" / "Translations" / "*.txt"), "Assets/Translations"),
    (str(ROOT / "Assets" / "i18n" / "*.json"), "Assets/i18n"),
    (str(ROOT / "Assets" / "orbea_colour_attributes.json"), "Assets"),
    (str(ROOT / "Assets" / "Sounds" / "*.wav"), "Assets/Sounds"),
    (str(ROOT / "VERSION.txt"), "."),
]

# Optional icon (won't fail if missing)
_icon = ROOT / "might work.ico"
_icon_path = str(_icon) if _icon.exists() else None

# The EXE icon is embedded via EXE(icon=...), but the running Qt app also loads
# the .ico at runtime to set the window/taskbar icon. Bundle it as data so
# Utilities.ResourcePaths.resource_path() can find it in sys._MEIPASS.
if _icon.exists():
    _datas.append((str(_icon), "."))


a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=_qt_runtime_binaries,
    datas=_datas,
    hiddenimports=[
        # Authenticated screens are registered by module name and imported lazily.
        "GUI_Qt.screens.TranslationsScreen",
        "GUI_Qt.screens.EarningsScreen",
        "GUI_Qt.screens.SpotifyScreen",
        "GUI_Qt.screens.ProductLookupScreen",
        "GUI_Qt.screens.FullHistoryScreen",
        "GUI_Qt.screens.ActivityScreen",
        "GUI_Qt.screens.SpecCheckerScreen",
        "GUI_Qt.screens.NameGetterScreen",
        "GUI_Qt.screens.CodeGetterScreen",
        "GUI_Qt.screens.ProductNameGetterScreen",
        "GUI_Qt.screens.BassoImageScreen",
        "GUI_Qt.screens.PinarelloImageScreen",
        "GUI_Qt.screens.CastelliUrlGetterScreen",
        "GUI_Qt.screens.CastelliImageDownloaderScreen",
        "GUI_Qt.screens.AbusUrlGetterScreen",
        "GUI_Qt.screens.OakleyUrlGetterScreen",
        "GUI_Qt.screens.AccountScreen",
        "GUI_Qt.screens.SettingsScreen",
        "GUI_Qt.screens.InfoScreen",
        # The Orbea screen loads these services lazily after login. Keep them
        # explicit so frozen builds include the complete workflow.
        "GUI_Qt.screens.OrbeaScreen",
        "GUI_Qt.screens.KrossScreen",
        "GUI_Qt.screens.FactorScreen",
        "GUI_Qt.factor.shared_data",
        "tools.factor_automation.shared_data",
        "GUI_Qt.factor.product_photos",
        "tools.factor_automation.product_photos",
        "GUI_Qt.kross.workers",
        "tools.kross_automation",
        "tools.kross_automation.dimensions",
        "tools.kross_automation.service",
        "tools.supplier_upload",
        "tools.orbea_automation",
        "tools.orbea_automation.catalogue",
        "tools.orbea_automation.collection",
        "tools.orbea_automation.features",
        "tools.orbea_automation.checkpoint",
        "tools.orbea_automation.descriptions",
        "tools.orbea_automation.models",
        "tools.orbea_automation.photos",
        "tools.orbea_automation.photo_packages",
        "tools.orbea_automation.custom_photos",
        "tools.orbea_automation.pimbo",
        "tools.orbea_automation.report",
        "tools.orbea_automation.service",
        "tools.orbea_automation.parallel_lookups",
        "tools.orbea_automation.parallel_downloads",
        "tools.orbea_automation.utils",
        "tools.orbea_automation.website",
        "tools.orbea_automation.upload",
        "tools.orbea_automation.specifications",
        "GUI_Qt.orbea.upload",
        "GUI_Qt.orbea.collection_log",
        "GUI_Qt.orbea.flow_layout",
        "tools.orbea_table_image_downloader",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # We no longer ship the legacy Flet UI.
        "flet",
        "flet_desktop",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Qt6Core uses Windows' native, unversioned ICU API. A foreign icuuc.dll on
# PATH (for example Poppler's ICU 78) exports versioned names and silently
# gets collected instead, causing QtCore to fail with WinError 127. Let the
# OS resolve its own ICU, just as it does when running the unfrozen app.
a.binaries = [
    entry for entry in a.binaries
    if Path(entry[0]).name.lower() != "icuuc.dll"
    and not Path(entry[0]).name.lower().startswith("icudt")
]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="UltraBike_Automatizacija",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=_icon_path,
)
