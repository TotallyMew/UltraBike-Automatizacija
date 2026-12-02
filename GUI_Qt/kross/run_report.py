"""Adapt the shared Orbea run board to KROSS presentation and retry controls."""
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from GUI_Qt.orbea.run_report import OrbeaRunReportDialog
from tools.kross_automation.run_report import STAGE_LABELS
from Utilities.UploadResultsReport import result_record, upload_result_row, write_upload_results


class KrossReportController:
    def __init__(self, screen):
        self.screen = screen
        self.dialog = None
        self.report_stage_labels = STAGE_LABELS

    def _t(self, key, fallback, **kwargs):
        if key == 'report.title':
            fallback = 'KROSS upload run'
        if key == 'report.retry_failed':
            fallback = 'Retry failed products'
        value = self.screen._tr('kross.' + key, **kwargs)
        if value != 'kross.' + key:
            return value
        # The run-board controls share the app's established translations.
        shared = self.screen._tr('orbea.upload.' + key, **kwargs)
        if shared != 'orbea.upload.' + key and key not in {'report.title', 'report.retry_failed'}:
            return shared
        return fallback.format(**kwargs)

    def show(self):
        report = self.screen._run_report
        if report is None:
            return
        if self.dialog is None:
            self.dialog = OrbeaRunReportDialog(self)
        if self.dialog.report is not report:
            self.dialog.set_report(report)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def refresh(self):
        if self.dialog is not None:
            if self.dialog.report is not self.screen._run_report:
                self.dialog.set_report(self.screen._run_report)
            self.dialog.refresh()

    def request_stop(self):
        self.screen._request_stop()

    def retry_report_products(self, status):
        report = self.screen._run_report
        if report is None or not report.finished or self.screen.is_running():
            return
        targets = tuple(match for match in report.matches if (
            status == 'failed' and report.key(match) in report.results and not report.results[report.key(match)].succeeded
        ) or (status == 'not_started' and report.key(match) not in report.started_products))
        if targets:
            # Retry uses the normal KROSS pipeline and the original selected
            # options. No resume/skip-completed-stage behaviour is introduced.
            self.screen._start_upload(targets=targets, options=report.options)

    def export_run_results(self):
        report = self.screen._run_report
        if report is None or not report.finished:
            return
        path, _ = QFileDialog.getSaveFileName(self.screen, self._t('report.export', 'Export results to Excel'),
            str((report.root or Path.cwd()) / 'kross-upload-results.xlsx'), 'Excel (*.xlsx)')
        if path:
            try:
                rows = [upload_result_row(match, result_record(report.results[report.key(match)])
                    if report.key(match) in report.results else None, brand='KROSS') for match in report.matches]
                write_upload_results(path, rows, context={'Run outcome': report.outcome()[1]})
            except Exception as error:
                self.screen._show_error(str(error))
