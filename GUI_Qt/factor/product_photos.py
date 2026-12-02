"""Colour-specific Factor photos from pasted Name/SKU columns, without Excel."""
import json
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, QSize, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout
from qfluentwidgets import BodyLabel, CaptionLabel, CardWidget, CheckBox, ComboBox, LineEdit, PlainTextEdit, PrimaryPushButton, PushButton

from GUI_Qt.styles.screen_theme import CARD_MARGINS
from GUI_Qt.styles.theme_config import RADII
from GUI_Qt.widgets import enable_table_copy
from tools.factor_automation.product_photos import FactorPhotoService, parse_products, group_rows, match_choice
from tools.factor_automation.service import FactorCollectionService, FactorUploadService


class FactorPhotoPanel(CardWidget):
    failed = Signal(str)

    def __init__(self, main, start_job, job_factory, *, service_factory=FactorPhotoService):
        super().__init__()
        self.setBorderRadius(RADII["md"])
        self.main, self._t = main, main.i18n.tr
        self.start_job, self.job_factory = start_job, job_factory
        self.service_factory, self.service = service_factory, service_factory()
        self.rows, self.inspection, self._labels, self._hints = [], {}, [], []
        self._loaded_text, self._saved, self._paths = "", {}, {}
        self._icons = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(*CARD_MARGINS)
        box.setSpacing(10)

        def text(widget, key):
            self._labels.append((widget, key))
            widget.setText(self._t(key))
            return widget

        def button(key, callback, layout, primary=False):
            result = text(PrimaryPushButton() if primary else PushButton(), key)
            result.clicked.connect(callback)
            layout.addWidget(result)
            return result

        box.addWidget(text(BodyLabel(), "factor.photos.title"))
        for key in ("factor.photos.hint", "factor.photos.review_hint"):
            hint = text(CaptionLabel(), key)
            hint.setWordWrap(True)
            self._hints.append(hint)
            box.addWidget(hint)
        self.products = PlainTextEdit()
        self.products.setFixedHeight(130)
        box.addWidget(self.products)
        buttons = QHBoxLayout()
        self.load_text = button("factor.photos.load_text", self._load_text, buttons)
        self.read = button("factor.photos.read", self._read, buttons, True)
        box.addLayout(buttons)
        self.groups = QTableWidget(0, 4)
        self.groups.setMinimumHeight(225)
        self.groups.verticalHeader().hide()
        for column, width in ((0, 210), (2, 210), (3, 150)):
            self.groups.setColumnWidth(column, width)
        self.groups.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        enable_table_copy(self.groups)
        box.addWidget(self.groups)
        self.inspect = button("factor.photos.inspect", self._inspect, box, True)
        self.table = QTableWidget(0, 6)
        self.table.setMinimumHeight(330)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setIconSize(QSize(80, 65))
        self.table.verticalHeader().hide()
        for column, width in ((0, 45), (1, 200), (2, 135), (3, 180), (4, 95)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.cellDoubleClicked.connect(self._preview)
        enable_table_copy(self.table)
        box.addWidget(self.table)
        buttons = QHBoxLayout()
        button("common.select_all", lambda: self._select(True), buttons)
        button("factor.select_none", lambda: self._select(False), buttons)
        box.addLayout(buttons)
        self.preview = button("factor.photos.preview", self._preview, box)
        self.output = LineEdit()
        buttons = QHBoxLayout()
        buttons.addWidget(self.output, 1)
        button("factor.output", self._browse, buttons)
        box.addLayout(buttons)
        self.force = text(CheckBox(), "factor.photos.force")
        box.addWidget(self.force)
        self.download = button("factor.photos.download", self._download, box, True)
        self.upload = button("factor.photos.upload", self._upload, box)
        self.status = CaptionLabel()
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self._restore()
        self.retranslate_ui()

    def retranslate_ui(self):
        for widget, key in self._labels:
            widget.setText(self._t(key))
        self.groups.setHorizontalHeaderLabels([self._t("factor.photos." + key) for key in ("build", "url", "wheelset", "status")])
        self.table.setHorizontalHeaderLabels([self._t(key) for key in ("factor.column.use", "factor.column.sku", "factor.column.colour",
            "factor.photos.source_colour", "factor.photos.photo", "factor.photos.status")])
        self._resize_hints()

    def _resize_hints(self):
        if self.width() > 200:
            width = self.width() - (CARD_MARGINS[0] + CARD_MARGINS[2])
            for hint in self._hints:
                hint.setFixedHeight(max(hint.fontMetrics().height(), hint.heightForWidth(width)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_hints()

    def _restore(self):
        from Utilities.AppPaths import get_data_dir
        try:
            settings = getattr(self.main, "settings", None)
            self._saved = json.loads(settings.get("factor_photo_inputs", "{}")) if settings else {}
            self.products.setPlainText(self._saved.get("text", ""))
            self.output.setText(self._saved.get("root", str(get_data_dir() / "factor-photos")))
            if self.products.toPlainText().strip():
                self._read()
        except (TypeError, ValueError, AttributeError):
            self._saved = {}

    def _remember(self):
        previous = self._saved
        self._saved = {"text": self.products.toPlainText(), "root": self.output.text(),
            "urls": {key: self.groups.item(i, 1).text() for i, key in enumerate(group_rows(self.rows))},
            "wheels": {key: self.groups.cellWidget(i, 2).currentData() or "" for i, key in enumerate(group_rows(self.rows))},
            "colours": {row.sku: self.table.cellWidget(i, 3).currentData() or "" for i, row in enumerate(self.rows)}}
        if not self.inspection:
            self._saved["wheels"] = previous.get("wheels", {})
            self._saved["colours"] = previous.get("colours", {})
        settings = getattr(self.main, "settings", None)
        if settings:
            settings.set("factor_photo_inputs", json.dumps(self._saved, ensure_ascii=False))

    def _load_text(self):
        path, _ = QFileDialog.getOpenFileName(self, self._t("factor.photos.load_text"), "", "Text (*.txt *.tsv)")
        if path:
            try:
                self.products.setPlainText(Path(path).read_text("utf-8-sig"))
                self._read()
            except Exception as error:
                self.failed.emit(str(error))

    def _read(self):
        try:
            rows = parse_products(self.products.toPlainText())
            self.rows, self.inspection, self._paths, self._icons = rows, {}, {}, {}
            self._loaded_text = self.products.toPlainText()
            self.groups.setRowCount(0)
            for key, members in group_rows(rows).items():
                i, parsed = self.groups.rowCount(), members[0].parsed
                self.groups.insertRow(i)
                title = " · ".join((parsed.model, parsed.groupset or parsed.package, parsed.wheels or "—"))
                item = QTableWidgetItem(title)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setToolTip(title)
                self.groups.setItem(i, 0, item)
                urls = {row.url for row in members if row.url}
                url = next(iter(urls)) if len(urls) == 1 else ""
                self.groups.setItem(i, 1, QTableWidgetItem(url or self._saved.get("urls", {}).get(key, "")))
                self.groups.setCellWidget(i, 2, ComboBox())
                self.groups.setItem(i, 3, QTableWidgetItem(self._t("factor.photos.unchecked")))
                self.groups.setRowHeight(i, 68)
            self.table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                use = QTableWidgetItem()
                use.setFlags(use.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                use.setCheckState(Qt.CheckState.Unchecked)
                self.table.setItem(i, 0, use)
                self.table.setItem(i, 1, QTableWidgetItem(row.sku))
                self.table.item(i, 1).setToolTip(row.name)
                self.table.setItem(i, 2, QTableWidgetItem(row.parsed.colour))
                self.table.setCellWidget(i, 3, ComboBox())
                self.table.setItem(i, 4, QTableWidgetItem())
                self.table.setItem(i, 5, QTableWidgetItem(self._t("factor.photos.unchecked")))
                self.table.setRowHeight(i, 70)
            self.status.setText(self._t("factor.photos.count").format(products=len(rows), builds=len(group_rows(rows))))
        except Exception as error:
            self.failed.emit(str(error))

    def _linked(self):
        if not self.rows or self.products.toPlainText() != self._loaded_text:
            raise ValueError(self._t("factor.photos.read_first"))
        urls = {key: self.groups.item(i, 1).text().strip() for i, key in enumerate(group_rows(self.rows))}
        return [replace(row, url=urls[row.group_key]) for row in self.rows]

    def _inspect(self):
        try:
            rows = self._linked()
            refresh = self.force.isChecked()
            self._remember()
            job = self.job_factory(lambda worker: self.service.inspect(rows, refresh=refresh,
                stopped=worker.is_cancelled, progress=worker.progress_changed.emit))
            job.succeeded.connect(self._inspected, Qt.ConnectionType.QueuedConnection)
            self._start(job, browser=False)
        except Exception as error:
            self.failed.emit(str(error))

    def _choices(self, values, selected):
        combo = ComboBox()
        combo.addItem(self._t("factor.photos.choose"), userData="")
        for value in values:
            combo.addItem(value, userData=value)
        index = combo.findData(selected)
        combo.setCurrentIndex(max(0, index))
        return combo

    def _start(self, job, *, browser):
        job.progress_changed.connect(self.status.setText, Qt.ConnectionType.QueuedConnection)
        self.start_job(job, browser=browser)

    def _inspected(self, inspection):
        self.inspection = inspection
        for i, (key, members) in enumerate(group_rows(self.rows).items()):
            info = inspection.get(key, {})
            wheels = info.get("wheelsets", [])
            selected = self._saved.get("wheels", {}).get(key) or match_choice(members[0].parsed.wheels, wheels, wheel=True)
            if not selected and len(wheels) == 1:
                selected = wheels[0]
            combo = self._choices(wheels, selected)
            if not wheels:
                combo.setItemText(0, self._t("factor.photos.no_wheels"))
                combo.setEnabled(False)
            self.groups.setCellWidget(i, 2, combo)
            self.groups.item(i, 3).setText(info.get("error") or info.get("title", self._t("factor.photos.unchecked")))
            self.groups.item(i, 3).setToolTip(self.groups.item(i, 3).text())
        for i, row in enumerate(self.rows):
            info = inspection.get(row.group_key, {})
            colours = info.get("colours", [])
            selected = self._saved.get("colours", {}).get(row.sku) or match_choice(row.parsed.colour, colours)
            self.table.setCellWidget(i, 3, self._choices(colours, selected))
            self.table.item(i, 0).setCheckState(Qt.CheckState.Checked if selected in colours and not info.get("error") else Qt.CheckState.Unchecked)
            message = info.get("error") or (self._t("factor.photos.matched") if selected in colours else self._t("factor.photos.missing"))
            self._message(i, message)
        self._refresh_previews()
        for i in range(self.groups.rowCount()):
            self.groups.cellWidget(i, 2).currentIndexChanged.connect(self._refresh_previews)
        for i in range(self.table.rowCount()):
            self.table.cellWidget(i, 3).currentIndexChanged.connect(self._refresh_previews)

    def _chosen(self):
        linked = self._linked()
        group_indices = {key: i for i, key in enumerate(group_rows(self.rows))}
        chosen = []
        for i, row in enumerate(linked):
            if self.table.item(i, 0).checkState() != Qt.CheckState.Checked:
                continue
            info = self.inspection.get(row.group_key, {})
            if info.get("error") or info.get("url") != row.url:
                raise ValueError(self._t("factor.photos.check_first"))
            colour = self.table.cellWidget(i, 3).currentData()
            wheel = self.groups.cellWidget(group_indices[row.group_key], 2).currentData()
            if colour not in info.get("colours", []) or (info.get("wheelsets") and wheel not in info["wheelsets"]):
                raise ValueError(self._t("factor.photos.choices_required") + ": " + row.sku)
            chosen.append(replace(row, website_colour=colour, website_wheels=wheel or ""))
        if not chosen:
            raise ValueError(self._t("factor.photos.select_required"))
        return chosen

    def _root(self):
        if not self.output.text().strip():
            raise ValueError(self._t("factor.output"))
        return Path(self.output.text()).expanduser().resolve()

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, self._t("factor.output"), self.output.text())
        if path:
            self.output.setText(path)

    def _download(self):
        try:
            rows, root, force = self._chosen(), self._root(), self.force.isChecked()
            self._remember()
            job = self.job_factory(lambda worker: self.service.collect(rows, root, force=force,
                stopped=worker.is_cancelled, progress=worker.progress_changed.emit))
            job.succeeded.connect(self._downloaded, Qt.ConnectionType.QueuedConnection)
            self._start(job, browser=False)
        except Exception as error:
            self.failed.emit(str(error))

    def _downloaded(self, records):
        for record in records:
            sku = record["row"]["sku"]
            i = next(i for i, row in enumerate(self.rows) if row.sku == sku)
            info = record["stages"].get("photos", {})
            self._message(i, info.get("error") or self._t("factor.photos.downloaded"))
        self._refresh_previews()

    def _refresh_previews(self, *_args):
        self._paths = {}
        try:
            linked = self._linked()
            indices = {key: i for i, key in enumerate(group_rows(self.rows))}
            for i, row in enumerate(linked):
                row = replace(row, website_colour=self.table.cellWidget(i, 3).currentData() or "",
                    website_wheels=self.groups.cellWidget(indices[row.group_key], 2).currentData() or "")
                folder = FactorCollectionService.package_path(row, self._root())
                item = self.table.item(i, 4)
                item.setIcon(QIcon())
                item.setText("")
                item.setToolTip("")
                paths = ()
                if (folder / "factor-product.json").is_file():
                    paths = FactorUploadService(None).local_photo_candidates(folder)
                    if paths:
                        self._paths[row.sku] = paths
                        item.setIcon(self._thumbnail(paths[0]))
                        item.setText(str(len(paths)))
                        item.setToolTip(str(paths[0]))
                message = self.table.item(i, 5).text()
                if not paths and message in {self._t("factor.photos.downloaded"), self._t("factor.photos.saved")}:
                    self._message(i, self._t("factor.photos.download_first"))
                elif paths and message == self._t("factor.photos.download_first"):
                    self._message(i, self._t("factor.photos.downloaded"))
        except (ValueError, OSError):
            pass

    def _thumbnail(self, path):
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        if key not in self._icons:
            # Do not keep a full 4472px pixmap for every product in the table.
            reader = QImageReader(str(path))
            reader.setScaledSize(reader.size().scaled(QSize(80, 65), Qt.AspectRatioMode.KeepAspectRatio))
            self._icons[key] = QIcon(QPixmap.fromImage(reader.read()))
        return self._icons[key]

    def _upload(self):
        try:
            rows, root, force = self._chosen(), self._root(), self.force.isChecked()
            self._remember()
            job = self.job_factory(lambda worker: self.service.upload(rows, root, self.main.driver, force=force,
                stopped=worker.is_cancelled, progress=worker.progress_changed.emit, item_finished=worker.item_finished.emit))
            job.item_finished.connect(self._uploaded, Qt.ConnectionType.QueuedConnection)
            job.succeeded.connect(self._upload_finished, Qt.ConnectionType.QueuedConnection)
            self._start(job, browser=True)
        except Exception as error:
            self.failed.emit(str(error))

    def _uploaded(self, result):
        i = next(i for i, row in enumerate(self.rows) if row.sku == result["sku"])
        self._message(i, result["error"] or self._t("factor.photos.saved"))

    def _message(self, i, message):
        self.table.item(i, 5).setText(message)
        self.table.item(i, 5).setToolTip(message)

    def _upload_finished(self, state):
        results = [state["results"][key] for key in state["selected"] if key in state["results"]]
        self.status.setText(self._t("factor.shared.summary").format(total=len(state["selected"]),
            saved=sum(item["status"] == "saved" for item in results), failed=sum(item["status"] == "failed" for item in results), skipped=0)
            + (" · " + self._t("factor.shared.stopped") if state["cancelled"] else ""))
        if state["error"]:
            self.failed.emit(state["error"])

    def _preview(self, *_args):
        try:
            self._refresh_previews()
            i = self.table.currentRow()
            paths = self._paths.get(self.rows[i].sku) if i >= 0 else None
            if not paths:
                raise ValueError(self._t("factor.photos.download_first"))
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths[0].parent)))
        except Exception as error:
            self.failed.emit(str(error))

    def _select(self, selected):
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
