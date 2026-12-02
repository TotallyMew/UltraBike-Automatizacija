"""Persistent overview of long-running application work."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from qfluentwidgets import (
    BodyLabel,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    PushButton,
    TitleLabel, qconfig,
)

from GUI_Qt.styles.screen_theme import PAGE_MARGINS, PAGE_SPACING, apply_screen_theme
from GUI_Qt.widgets.EmptyStateWidget import TableEmptyStack
from GUI_Qt.widgets.ResponsiveWidget import ResponsiveWidget
from GUI_Qt.widgets.workspace import (
    WorkspaceColumns,
    bind_text,
    card,
    connect_signal,
    heading,
)
from Managers.OperationTracker import OperationStatus, TERMINAL_STATUSES


class ActivityScreen(ResponsiveWidget):
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main = main_window
        self.tracker = main_window.operation_tracker
        self._records = []
        self._records_by_id = {}
        self._activity_filter = "all"
        self._filter_buttons = {}
        self._build_ui()
        connect_signal(
            self.tracker.operationChanged,
            self,
            lambda _operation_id: self.refresh(),
        )
        self.retranslate_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*PAGE_MARGINS)
        layout.setSpacing(PAGE_SPACING)

        header = QHBoxLayout()
        self.title_label = TitleLabel("")
        self.summary_label = BodyLabel("")
        self.refresh_button = PushButton(FluentIcon.SYNC, "")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.title_label)
        header.addStretch()
        header.addWidget(self.summary_label)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        filters = QHBoxLayout()
        for value, key in (
            ("all", "layout.all"),
            ("running", "layout.running"),
            ("attention", "layout.attention"),
            ("done", "layout.done"),
        ):
            button = bind_text(PushButton(), self.main, key)
            button.setCheckable(True)
            button.setChecked(value == "all")
            button.clicked.connect(
                lambda _checked=False, status=value: self._set_activity_filter(status)
            )
            self._filter_buttons[value] = button
            filters.addWidget(button)
        filters.addStretch()
        layout.addLayout(filters)

        self._workspace = WorkspaceColumns()
        layout.addWidget(self._workspace, 1)

        table_card, table_box = card()
        self.table = QTableWidget(0, 8)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(400)
        self.table.setColumnHidden(5, True)
        self.table.setColumnHidden(7, True)
        for column, width in ((0, 160), (1, 100), (2, 110), (3, 130)):
            self.table.setColumnWidth(column, width)
        self.table.itemSelectionChanged.connect(self._update_actions)
        self._table_stack = TableEmptyStack(
            self.table,
            "No recorded operations yet",
            "Background jobs, batch uploads, and tool runs will appear here.",
            icon=FluentIcon.HISTORY,
            parent=table_card,
        )
        table_box.addWidget(self._table_stack)
        self._workspace.main_layout.addWidget(table_card)

        details_card, details_box = card()
        details_box.addWidget(heading(self.main, "layout.selected_job"))
        self._job_details = BodyLabel()
        self._job_details.setWordWrap(True)
        details_box.addWidget(self._job_details)

        self.open_workflow_button = PushButton(FluentIcon.APPLICATION, "")
        self.open_output_button = PushButton(FluentIcon.FOLDER, "")
        self.copy_button = PushButton(FluentIcon.COPY, "")
        self.cancel_button = PushButton(FluentIcon.CANCEL, "")
        self.open_workflow_button.clicked.connect(self._open_workflow)
        self.open_output_button.clicked.connect(self._open_output)
        self.copy_button.clicked.connect(self._copy_diagnostics)
        self.cancel_button.clicked.connect(self._cancel)
        for button in (
            self.open_workflow_button,
            self.open_output_button,
            self.copy_button,
            self.cancel_button,
        ):
            details_box.addWidget(button)
        self._workspace.side_layout.addWidget(details_card)
        self._workspace.side_layout.addStretch()

        self._apply_screen_theme = lambda: apply_screen_theme(self, "ActivityScreen")
        connect_signal(qconfig.themeChangedFinished, self, self._apply_screen_theme)
        self._apply_screen_theme()
        self._update_actions()

    def _set_activity_filter(self, value: str) -> None:
        self._activity_filter = value
        for item, control in self._filter_buttons.items():
            control.setChecked(item == value)
        self.refresh()

    def _filter_records(self, records):
        status = self._activity_filter
        if status == "all":
            return records
        if status == "running":
            return [r for r in records if r.status not in TERMINAL_STATUSES]
        if status == "attention":
            return [
                r
                for r in records
                if r.status
                in (
                    OperationStatus.PARTIAL,
                    OperationStatus.FAILED,
                    OperationStatus.INTERRUPTED,
                )
            ]
        return [
            r
            for r in records
            if r.status in (OperationStatus.SUCCEEDED, OperationStatus.CANCELLED)
        ]

    def _update_job_details(self) -> None:
        record = self._selected()
        tr = self.main.i18n.tr
        if not record:
            self._job_details.setText(tr("layout.select_job"))
            return
        parts = [
            tr("activity.kind." + record.kind.value),
            tr("activity.status." + record.status.value),
        ]
        for key, value in (
            ("stage", record.stage),
            ("message", record.message),
            ("output", record.output_path),
        ):
            if value:
                parts.append(tr("activity.column." + key) + ": " + str(value))
        if record.error_summary:
            parts.append(record.error_summary)
        self._job_details.setText("\n\n".join(parts))

    def _selected(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is not None:
            record_id = item.data(Qt.ItemDataRole.UserRole)
            if record_id is not None:
                return self._records_by_id.get(record_id)
        if row < len(self._records):
            return self._records[row]
        return None

    def refresh(self) -> None:
        selected = self._selected()
        selected_id = selected.id if selected else ""
        all_records = self.tracker.list(limit=500)
        self._records = self._filter_records(all_records)
        self._records_by_id = {record.id: record for record in self._records}
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self._records))
        for row, record in enumerate(self._records):
            progress = (
                f"{record.current}/{record.total} ({record.progress_percent}%)"
                if record.total
                else (str(record.current) if record.current else "—")
            )
            values = (
                self.main.i18n.tr(f"activity.kind.{record.kind.value}"),
                self.main.i18n.tr(f"activity.status.{record.status.value}"),
                progress,
                record.stage,
                record.message or record.error_summary,
                record.source_route,
                record.updated_at.replace("T", " ")[:19],
                record.output_path,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value or ""))
                item.setToolTip(str(value or ""))
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, record.id)
                self.table.setItem(row, column, item)
        self.table.setSortingEnabled(True)
        if selected_id:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == selected_id:
                    self.table.selectRow(row)
                    break
        if not self._records:
            if self._activity_filter != "all" or all_records:
                self._table_stack.set_empty(
                    True,
                    title="No jobs match this filter",
                    description="Switch back to All to view all recorded operations.",
                    action_text="Show all",
                    on_action=lambda: self._set_activity_filter("all"),
                )
            else:
                self._table_stack.set_empty(
                    True,
                    title="No recorded operations yet",
                    description="Background jobs, batch uploads, and tool runs will appear here.",
                    action_text="",
                )
        else:
            self._table_stack.set_empty(False)
        self.summary_label.setText(
            self.main.i18n.tr(
                "activity.summary",
                running=self.tracker.running_count(),
                total=len(self._records),
            )
        )
        self._update_actions()

    def _update_actions(self) -> None:
        if hasattr(self, "_update_job_details"):
            self._update_job_details()
        record = self._selected()
        self.cancel_button.setEnabled(
            bool(record and record.status not in TERMINAL_STATUSES)
        )
        from GUI_Qt.routes import ROUTE_REGISTRY, resolve_route_key
        self.open_workflow_button.setEnabled(bool(record and resolve_route_key(record.source_route) in ROUTE_REGISTRY))
        self.open_output_button.setEnabled(
            bool(record and record.output_path and Path(record.output_path).exists())
        )
        self.copy_button.setEnabled(record is not None)

    def _cancel(self) -> None:
        record = self._selected()
        if record:
            self.tracker.request_cancel(record.id)

    def _open_workflow(self) -> None:
        record = self._selected()
        if record:
            self.main.open_route(record.source_route)

    def _open_output(self) -> None:
        record = self._selected()
        if not record or not record.output_path:
            return
        target = Path(record.output_path)
        if target.is_file():
            target = target.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.resolve())))

    def _copy_diagnostics(self) -> None:
        record = self._selected()
        if not record:
            return
        QGuiApplication.clipboard().setText(self.tracker.diagnostics(record.id))
        InfoBar.success(
            title=self.main.i18n.tr("common.success"),
            content=self.main.i18n.tr("activity.copied"),
            position=InfoBarPosition.TOP,
            duration=2000,
            parent=self,
        )

    def retranslate_ui(self) -> None:
        tr = self.main.i18n.tr
        self.title_label.setText(tr("activity.title"))
        self.refresh_button.setText(tr("activity.refresh"))
        self.cancel_button.setText(tr("activity.cancel"))
        self.open_workflow_button.setText(tr("activity.open_workflow"))
        self.open_output_button.setText(tr("activity.open_output"))
        self.copy_button.setText(tr("activity.copy_diagnostics"))
        self.table.setHorizontalHeaderLabels(
            [
                tr("activity.column.kind"), tr("activity.column.status"),
                tr("activity.column.progress"), tr("activity.column.stage"),
                tr("activity.column.message"), tr("activity.column.source"),
                tr("activity.column.updated"), tr("activity.column.output"),
            ]
        )
        self.refresh()
