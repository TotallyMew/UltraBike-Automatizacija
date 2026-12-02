"""Orbea browser count widget plus re-exports of shared PIMBO browser pool primitives."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, ComboBox

from tools.pimbo_automation.browser_pool import (
    BrowserTaskQueue,
    PackageLocks,
    PimboBrowserPool,
    ProductClaims,
    PublicBrowserPool,
    driver_service,
    grouped_indexes,
    upload_tasks,
)


class BrowserCountControl(QWidget):
    def __init__(self, screen, parent=None, *, downloads=False):
        super().__init__(parent)
        self.screen = screen
        self.downloads = downloads
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        row = QHBoxLayout()
        self.label = BodyLabel(self)
        self.label.setWordWrap(True)
        self.combo = ComboBox(self)
        for count in range(1, 5):
            self.combo.addItem(str(count), userData=count)
        self.combo.setMinimumHeight(38)
        self.combo.setFixedWidth(80)
        try:
            count = max(1, min(4, int(screen._setting_get("orbea_browser_count", 1))))
        except (TypeError, ValueError):
            count = 1
        self.combo.setCurrentIndex(count - 1)
        row.addWidget(self.label)
        row.addWidget(self.combo)
        row.addStretch()
        box.addLayout(row)
        self.hint = CaptionLabel(self)
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        self.combo.currentIndexChanged.connect(self._changed)
        self.retranslate_ui()

    @property
    def count(self):
        return self.combo.currentData() or 1

    def _changed(self):
        self.screen._setting_set("orbea_browser_count", self.count)
        # All Orbea workflows share the setting without changing an active run.
        for panel_name in ("_upload_panel", "_model_copy_panel", "_source_panel"):
            other = getattr(getattr(self.screen, panel_name, None), "browsers", None)
            if other is not None and other is not self:
                blocked = other.combo.blockSignals(True)
                other.combo.setCurrentIndex(self.count - 1)
                other.combo.blockSignals(blocked)
                update = getattr(other.parent(), "update_state", None)
                if callable(update):
                    update()
        update = getattr(self.parent(), "update_state", None)
        if callable(update):
            update()
        else:
            self.screen._update_action_states()

    def retranslate_ui(self):
        if self.downloads:
            self.label.setText(self.screen._t("orbea.browsers.download_label", "Orbea lookup and download browsers"))
            self.hint.setText(self.screen._t("orbea.browsers.download_hint", "Check different model codes and download pages with 1–4 browsers. Pimbo scanning uses your connected browser. Colour/size variants and related builds stay together; completed matches resume from the saved run."))
        else:
            self.label.setText(self.screen._t("orbea.browsers.label", "Pimbo browsers"))
            self.hint.setText(self.screen._t("orbea.browsers.hint", "Uploads, source reading and copying use separate signed-in browsers. Stop finishes active products before closing extra browsers."))


__all__ = [
    "BrowserCountControl",
    "BrowserTaskQueue",
    "PackageLocks",
    "PimboBrowserPool",
    "ProductClaims",
    "PublicBrowserPool",
    "driver_service",
    "grouped_indexes",
    "upload_tasks",
]
