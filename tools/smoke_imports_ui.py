"""Small import smoke-test script.

This is used during refactors to quickly validate there are no syntax/import errors
in UI modules without launching the full application.
"""

from __future__ import annotations

import sys
import importlib
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


import py_compile


ORBEA_UI_MODULES = (
    "GUI_Qt.screens.OrbeaScreen",
    "GUI_Qt.orbea.actions",
    "GUI_Qt.orbea.controller",
    "GUI_Qt.orbea.direct_workflow",
    "GUI_Qt.orbea.description_workflow",
    "GUI_Qt.orbea.photo_workflow",
    "GUI_Qt.orbea.table_image_workflow",
    "GUI_Qt.orbea.workers",
    "GUI_Qt.orbea.tabs",
    "GUI_Qt.orbea.upload",
)


def main() -> None:
    # Compile first, then check imports without constructing application windows.
    to_compile = [
        PROJECT_ROOT / "Database" / "DatabaseManager.py",
        PROJECT_ROOT / "Database" / "SessionManager.py",
        PROJECT_ROOT / "Managers" / "PimboProductEditor.py",
        PROJECT_ROOT / "Managers" / "EarningsManager.py",
        PROJECT_ROOT / "Managers" / "SpotifyManager.py",
        PROJECT_ROOT / "Utilities" / "BackupManager.py",
        PROJECT_ROOT / "Utilities" / "Updater.py",
        PROJECT_ROOT / "Utilities" / "ProductNavigationHandler.py",
        PROJECT_ROOT / "tools" / "pimbo_lock.py",
        PROJECT_ROOT / "tools" / "pinarello_image_downloader.py",
        PROJECT_ROOT / "GUI_Qt" / "workers" / "login_workers.py",
        PROJECT_ROOT / "GUI_Qt" / "workers" / "spotify_workers.py",
        PROJECT_ROOT / "GUI_Qt" / "styles" / "global_styles.py",
        PROJECT_ROOT / "GUI_Qt" / "styles" / "theme_config.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "SpecCheckerScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "NameGetterScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "BrandToolsScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "KrossScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "FactorScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "EarningsScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "ActivityScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "screens" / "SpotifyScreen.py",
        PROJECT_ROOT / "GUI_Qt" / "routes.py",
        PROJECT_ROOT / "GUI_Qt" / "services" / "navigation.py",
        PROJECT_ROOT / "GUI_Qt" / "services" / "updates.py",
        PROJECT_ROOT / "GUI_Qt" / "services" / "errors.py",
        PROJECT_ROOT / "GUI_Qt" / "services" / "shutdown.py",
        PROJECT_ROOT / "GUI_Qt" / "earnings" / "dialogs.py",
        PROJECT_ROOT / "GUI_Qt" / "earnings" / "widgets.py",
        PROJECT_ROOT / "GUI_Qt" / "earnings" / "presentation.py",
        PROJECT_ROOT / "GUI_Qt" / "MainWindow.py",
    ]
    to_compile.extend(
        PROJECT_ROOT.joinpath(*module.split(".")).with_suffix(".py")
        for module in ORBEA_UI_MODULES
    )
    for path in to_compile:
        py_compile.compile(str(path), doraise=True)
    modules = [
        "Database.DatabaseManager",
        "Database.SessionManager",
        "Managers.PimboProductEditor",
        "Managers.EarningsManager",
        "Managers.SpotifyManager",
        "Utilities.BackupManager",
        "Utilities.Updater",
        "Utilities.ProductNavigationHandler",
        "tools.pimbo_lock",
        "tools.pinarello_image_downloader",
        "GUI_Qt.workers.login_workers",
        "GUI_Qt.workers.spotify_workers",
        "GUI_Qt.screens.SpecCheckerScreen",
        "GUI_Qt.screens.NameGetterScreen",
        "GUI_Qt.screens.BrandToolsScreen",
        "GUI_Qt.screens.KrossScreen",
        "GUI_Qt.screens.FactorScreen",
        "GUI_Qt.screens.EarningsScreen",
        "GUI_Qt.screens.ProductLookupScreen",
        "GUI_Qt.screens.FullHistoryScreen",
        "GUI_Qt.screens.ActivityScreen",
        "GUI_Qt.screens.SpotifyScreen",
        "GUI_Qt.routes",
        "GUI_Qt.services.navigation",
        "GUI_Qt.services.updates",
        "GUI_Qt.services.errors",
        "GUI_Qt.services.shutdown",
        "GUI_Qt.earnings.dialogs",
        "GUI_Qt.earnings.widgets",
        "GUI_Qt.earnings.presentation",
        "GUI_Qt.MainWindow",
    ]
    modules.extend(ORBEA_UI_MODULES)
    for module_name in modules:
        importlib.import_module(module_name)
    print("compile-and-import-ok")


if __name__ == "__main__":
    main()
