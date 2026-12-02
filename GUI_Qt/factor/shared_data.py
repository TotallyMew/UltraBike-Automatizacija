"""Operator-provided geometry, description and family for a list of SKUs."""
import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, CardWidget, CheckBox, LineEdit, PlainTextEdit, PrimaryPushButton, PushButton

from GUI_Qt.styles.screen_theme import CARD_MARGINS
from GUI_Qt.styles.theme_config import RADII
from GUI_Qt.widgets import enable_table_copy
from tools.factor_automation.model_copy import parse_codes
from tools.factor_automation.shared_data import FactorSharedData, FactorSharedDataService


class FactorSharedDataPanel(CardWidget):
    failed = Signal(str)

    def __init__(self, main, start_job, job_factory, selected_targets, *, service_factory=FactorSharedDataService):
        super().__init__()
        self.setBorderRadius(RADII["md"])
        self.main, self._t = main, main.i18n.tr
        self.start_job, self.job_factory = start_job, job_factory
        self.selected_targets, self.service_factory = selected_targets, service_factory
        self._labels = []
        self._hints = []
        self._last_result = None
        box = QVBoxLayout(self)
        box.setContentsMargins(*CARD_MARGINS)
        box.setSpacing(10)

        def text(widget, key):
            self._labels.append((widget, key))
            widget.setText(self._t(key))
            return widget

        box.addWidget(text(BodyLabel(), "factor.shared.title"))
        hint = text(CaptionLabel(), "factor.shared.hint")
        hint.setWordWrap(True)
        self._hints.append(hint)
        box.addWidget(hint)
        box.addWidget(text(CaptionLabel(), "factor.shared.skus"))
        self.skus = PlainTextEdit()
        self.skus.setFixedHeight(130)
        box.addWidget(self.skus)
        self.from_groups = text(PushButton(), "factor.shared.from_groups")
        self.from_groups.clicked.connect(self._use_targets)
        box.addWidget(self.from_groups)
        self.checks = {}
        self.geometry = LineEdit()
        geometry_row = QWidget()
        row = QHBoxLayout(geometry_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.geometry, 1)
        self.browse = text(PushButton(), "factor.shared.browse")
        self.browse.clicked.connect(self._browse)
        row.addWidget(self.browse)
        self.description = PlainTextEdit()
        self.description.setFixedHeight(180)
        self.family = LineEdit()
        self.family.setText("Dviračiai")
        for name, field in (("geometry", geometry_row), ("description", self.description), ("family", self.family)):
            check = text(CheckBox(), "factor.shared." + name)
            check.setChecked(True)
            check.toggled.connect(field.setEnabled)
            self.checks[name] = check
            box.addWidget(check)
            box.addWidget(field)
        hint = text(CaptionLabel(), "factor.shared.translations")
        hint.setWordWrap(True)
        self._hints.append(hint)
        box.addWidget(hint)
        self.force = text(CheckBox(), "factor.shared.force")
        box.addWidget(self.force)
        self.apply = text(PrimaryPushButton(), "factor.shared.apply")
        self.apply.clicked.connect(self._apply)
        box.addWidget(self.apply)
        self.status = CaptionLabel()
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.results = QTableWidget(0, 4)
        self.results.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results.setMinimumHeight(210)
        self.results.verticalHeader().hide()
        for column, width in ((0, 205), (1, 100), (2, 135)):
            self.results.setColumnWidth(column, width)
        self.results.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        enable_table_copy(self.results)
        box.addWidget(self.results)
        self._restore()
        self.retranslate_ui()

    def retranslate_ui(self):
        for widget, key in self._labels:
            widget.setText(self._t(key))
        self.results.setHorizontalHeaderLabels([self._t(key) for key in (
            "factor.column.sku", "factor.copy.status_column", "orbea.upload.report.column_step", "orbea.upload.report.column_message")])
        records = [self.results.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(self.results.rowCount())]
        for record in records:
            self._item_finished(record)
        if self._last_result is not None:
            self._show_summary(self._last_result)
        self._resize_hints()

    def _resize_hints(self):
        if self.width() > 200:
            width = self.width() - (CARD_MARGINS[0] + CARD_MARGINS[2])
            for label in self._hints:
                label.setMinimumHeight(max(label.fontMetrics().height(), label.heightForWidth(width)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_hints()

    def _restore(self):
        settings = getattr(self.main, "settings", None)
        if not settings:
            return
        try:
            data = json.loads(settings.get("factor_shared_inputs", "{}"))
            self.skus.setPlainText(data.get("skus", ""))
            self.geometry.setText(data.get("geometry", ""))
            self.description.setPlainText(data.get("description", ""))
            self.family.setText(data.get("family", "Dviračiai"))
            for name, check in self.checks.items():
                check.setChecked(data.get("selected", {}).get(name, True))
        except (TypeError, ValueError, AttributeError):
            pass

    def _root(self):
        from Utilities.AppPaths import get_data_dir
        return get_data_dir() / "factor-shared-content"

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, self._t("factor.shared.browse"), self.geometry.text(),
            "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp *.tif *.tiff)")
        if path:
            self.geometry.setText(path)

    def _use_targets(self):
        try:
            codes = self.selected_targets()
            if not codes:
                raise ValueError(self._t("factor.copy.select_required"))
            self.skus.setPlainText("\n".join(dict.fromkeys(codes)))
        except Exception as error:
            self.failed.emit(str(error))

    def _apply(self):
        try:
            request = FactorSharedData(tuple(parse_codes(self.skus.toPlainText())),
                Path(self.geometry.text()) if self.checks["geometry"].isChecked() else None,
                self.description.toPlainText() if self.checks["description"].isChecked() else None,
                self.family.text() if self.checks["family"].isChecked() else None).validate()
            settings = getattr(self.main, "settings", None)
            if settings:
                settings.set("factor_shared_inputs", json.dumps({"skus": self.skus.toPlainText(), "geometry": self.geometry.text(),
                    "description": self.description.toPlainText(), "family": self.family.text(),
                    "selected": {name: check.isChecked() for name, check in self.checks.items()}}, ensure_ascii=False))
            root, force = self._root(), self.force.isChecked()
            self._last_result = None
            self.results.setRowCount(0)
            self.status.setText(self._t("factor.shared.running"))
            job = self.job_factory(lambda worker: self.service_factory(self.main.driver).run(request, root,
                force=force, cancellation=worker, progress=worker.progress_changed.emit, item_finished=worker.item_finished.emit))
            job.item_finished.connect(self._item_finished, Qt.ConnectionType.QueuedConnection)
            job.progress_changed.connect(self.status.setText, Qt.ConnectionType.QueuedConnection)
            job.succeeded.connect(self._completed, Qt.ConnectionType.QueuedConnection)
            self.start_job(job, browser=True)
        except Exception as error:
            self.failed.emit(str(error))

    def _item_finished(self, result):
        row = next((index for index in range(self.results.rowCount()) if self.results.item(index, 0).text() == result["sku"]), None)
        if row is None:
            row = self.results.rowCount()
            self.results.insertRow(row)
        status = self._t("factor.shared.status." + result["status"])
        stage = self._t("factor.shared.step." + result["stage"])
        for column, value in enumerate((result["sku"], status, stage, result["error"])):
            item = QTableWidgetItem(value)
            if column == 0:
                item.setData(Qt.ItemDataRole.UserRole, result)
            item.setToolTip(value)
            self.results.setItem(row, column, item)

    def _completed(self, result):
        self._last_result = result
        self._show_summary(result)
        if result["error"]:
            self.failed.emit(result["error"])

    def _show_summary(self, result):
        values = [result["results"][sku] for sku in result["skus"] if sku in result["results"]]
        self.status.setText(self._t("factor.shared.summary").format(
            saved=sum(item["status"] == "saved" for item in values), failed=sum(item["status"] == "failed" for item in values),
            skipped=sum(item["status"] == "duplicate" for item in values),
            total=len(result["skus"])) + (" · " + self._t("factor.shared.stopped") if result["cancelled"] else ""))
