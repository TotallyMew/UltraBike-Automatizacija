"""KROSS UI/report parity without changing supplier execution semantics."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from GUI_Qt.i18n import I18nManager
from GUI_Qt.kross.workers import KrossCollectionWorker, KrossSkuCollectionWorker, KrossUploadWorker
from GUI_Qt.screens.KrossScreen import KrossScreen
from Managers.PimboProductEditor import PimPreparationResult, PimPreparationStatus
from tools.kross_automation import KrossAutomationService, KrossCollectionOptions, KrossDiscoveryResult, KrossMatch, KrossUploadResult, KrossWorkflowOptions
from tools.kross_automation.run_report import KrossRunReport
from tools.orbea_automation.models import PimboFilterSpec
from tools.orbea_automation.run_report import OrbeaRunReport
from Utilities.UploadResultsReport import result_record


def result(match, *, success=True, options=None):
    return KrossUploadResult(match, PimPreparationResult(match.sku,
        status=PimPreparationStatus.SAVED_AUTOMATICALLY if success else PimPreparationStatus.FAILED,
        error='' if success else 'Description failed',
        warnings=() if success else ('Description source: HTML differs',)),
        options=options or KrossWorkflowOptions(), completed_stages=options.selected_stages if success and options else ())


class KrossWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.main = QWidget()
        self.main.i18n, self.main.settings, self.main.driver = I18nManager(), None, None
        self.screen = KrossScreen(self.main)
        self.screen._output_input.setText(str(self.root))
        self.matches = tuple(KrossMatch(code, 'collected', kross_product_name=name,
            variant_skus=(code,), local_folder=str(self.root / code)) for code, name in (
                ('KRAL0000000001', 'Alta 2.0'), ('KRAL0000000002', 'Alta 2.0'),
                ('KREV0000000003', 'Evado C400')))
        self.screen._upload_results[(self.matches[1].sku, self.matches[1].local_folder)] = result_record(result(self.matches[1], success=False))
        self.screen._populate_table(self.matches)
        self.addCleanup(self.cleanup_screen)

    def cleanup_screen(self):
        self.screen._upload_worker = None
        self.screen._collection_worker = None
        self.screen.shutdown()
        if self.screen._report_controller.dialog:
            self.screen._report_controller.dialog.deleteLater()
        self.screen.deleteLater()
        self.main.deleteLater()

    def test_repair_action_uses_every_package_instead_of_filtered_selection(self):
        self.screen._products_toolbar.search.setText('Evado')
        with patch.object(KrossAutomationService, 'load_local_packages',
                return_value=KrossDiscoveryResult(self.matches)), \
             patch.object(self.screen, '_start_upload') as start:
            self.screen._start_table_repair()
        self.assertEqual(start.call_args.kwargs['targets'], self.matches)
        self.assertEqual(set(start.call_args.kwargs['options'].selected_stages),
                         {'size_tables', 'geometry', 'save'})
        self.assertTrue(start.call_args.kwargs['refresh_tables'])

    def test_search_filters_upload_targets_without_changing_hidden_selections(self):
        toolbar = self.screen._products_toolbar
        toolbar.search.setText('Alta')
        self.assertEqual(self.screen._selected_ready_matches(), self.matches[:2])
        toolbar.clear_selection.click()
        self.assertEqual(self.screen._selected_ready_matches(), ())
        toolbar.search.clear()
        self.assertEqual(self.screen._selected_ready_matches(), (self.matches[2],))

    def test_status_selection_and_code_actions_preserve_other_rows(self):
        toolbar = self.screen._products_toolbar
        toolbar.status.setCurrentIndex(toolbar.status.findData('failed'))
        self.assertEqual(self.screen._selected_ready_matches(), (self.matches[1],))
        self.screen._select_status('failed', False)
        toolbar.status.setCurrentIndex(0)
        self.assertEqual(self.screen._selected_ready_matches(), (self.matches[0], self.matches[2]))
        toolbar.search.setText('Alta')
        toolbar.prefixes.setText('KREV')
        toolbar.exclude.click()
        toolbar.search.clear()
        self.assertEqual(self.screen._selected_ready_matches(), (self.matches[0],))
        toolbar.include.click()
        self.assertEqual(self.screen._selected_ready_matches(), (self.matches[0], self.matches[2]))

    def test_busy_job_locks_mutating_controls_but_keeps_inspection_controls(self):
        self.screen._upload_worker = SimpleNamespace(_stop_requested=False)
        self.screen._update_action_state()
        toolbar = self.screen._products_toolbar
        self.assertFalse(toolbar.clear_list.isEnabled())
        self.assertFalse(toolbar.select_all.isEnabled())
        self.assertFalse(self.screen._source_modes.isEnabled())
        self.assertTrue(toolbar.search.isEnabled())
        self.assertTrue(self.screen._log_panel.search.isEnabled())
        self.screen._clear_products()
        self.assertEqual(len(self.screen._matches), 3)

    def test_stage_and_source_preferences_round_trip(self):
        values = {}
        settings = SimpleNamespace(get=lambda key, default=None: values.get(key, default),
                                   set=lambda key, value: values.__setitem__(key, value))
        self.screen.settings = settings
        self.screen._stage_checks['description_magic_ai'].setChecked(False)
        self.screen._collection_checks['dimensions'].setChecked(False)
        self.screen._source_modes.setCurrentIndex(1)
        self.screen._save_settings()
        self.screen._stage_checks['description_magic_ai'].setChecked(True)
        self.screen._collection_checks['dimensions'].setChecked(True)
        self.screen._load_settings()
        self.assertFalse(self.screen._workflow_options().description_magic_ai)
        self.assertFalse(self.screen._collection_options().dimensions)
        self.assertEqual(self.screen._source_modes.currentIndex(), 1)

    def test_run_report_supports_pasted_products_and_persists_failure_evidence(self):
        report = KrossRunReport(self.matches, KrossWorkflowOptions(), self.root)
        report.start_product(self.matches[0])
        report.stage_changed(self.matches[0], 'description_source', 'failed', 'Source Code dialog did not close')
        report.add_result(result(self.matches[0], success=False))
        report.finish(stop_requested=True)
        self.assertEqual(report.counts['failed'], 1)
        self.assertEqual(report.counts['not_started'], 2)
        self.assertIn('KROSS', report.log_path.read_text(encoding='utf-8'))
        snapshot = json.loads(report.snapshot_path.read_text(encoding='utf-8'))
        self.assertEqual(snapshot['products'][0]['name'], 'Alta 2.0')
        self.assertTrue(report.failure_groups())
        self.screen._run_report = report
        self.screen._report_controller.show()
        dialog = self.screen._report_controller.dialog
        self.assertEqual(dialog.windowTitle(), 'KROSS upload run')
        self.assertEqual(dialog.retry_failed.text(), 'Retry failed products')
        self.assertTrue(dialog.retry_pending.isEnabled())

    def test_report_retry_uses_original_options_and_only_failed_products(self):
        options = KrossWorkflowOptions.only('brand', 'save')
        report = KrossRunReport(self.matches, options)
        report.add_result(result(self.matches[0], success=False))
        report.add_result(result(self.matches[1], success=True))
        report.finish()
        self.screen._run_report = report
        with patch.object(self.screen, '_start_upload') as start:
            self.screen._report_controller.retry_report_products('failed')
            start.assert_called_once_with(targets=(self.matches[0],), options=options)
        with patch.object(self.screen, '_start_upload') as start:
            self.screen._report_controller.retry_report_products('not_started')
            start.assert_called_once_with(targets=(self.matches[2],), options=options)

    def test_collection_log_groups_downloads_by_sku_and_filters_without_losing_details(self):
        log = self.screen._log_panel
        report = KrossRunReport((), KrossWorkflowOptions.only(), self.root, kind='collection')
        log.bind(report)
        self.screen._activity_kind = 'collection'
        self.screen._log_message('Collecting KROSS data for KRAL0000000001')
        self.screen._log_message('Downloaded photo 1/2')
        self.screen._log_message('Warning: geometry is missing')
        self.assertEqual(report.entries[1].product, 'KRAL0000000001')
        log.level.setCurrentIndex(log.level.findData('warning'))
        self.assertEqual(len(log.entries()), 1)
        self.assertEqual(len(report.entries), 3)
        self.assertIn('Downloaded photo 1/2', report.log_path.read_text(encoding='utf-8'))

    def run_ui_upload(self, *, stop_after_first=False):
        self.main.driver = object()
        service = Mock()
        self.screen.service_factory = lambda driver: service
        calls = []
        def upload(match, root, *, options, progress):
            calls.append(match)
            progress.stage_changed('brand', 'running')
            progress('Setting KROSS brand')
            progress.stage_changed('brand', 'done')
            if stop_after_first:
                self.screen._request_stop()
            return result(match, options=options)
        service.upload_and_save.side_effect = upload
        with patch.object(KrossUploadWorker, 'start', lambda worker: worker.run()), \
                patch('GUI_Qt.screens.KrossScreen.InfoBar.success') as success, \
                patch('GUI_Qt.screens.KrossScreen.InfoBar.warning') as warning:
            self.screen._start_upload()
        self.assertIsNone(self.screen._upload_worker)
        self.assertTrue(self.screen._run_report.finished)
        self.assertTrue(self.screen._run_report.snapshot_path.is_file())
        self.assertFalse(self.screen._owns_browser_lease)
        return calls, success, warning

    def test_normal_upload_wires_worker_results_progress_and_saved_report(self):
        calls, success, warning = self.run_ui_upload()
        self.assertEqual(calls, list(self.matches))
        self.assertEqual(self.screen._run_report.counts['succeeded'], 3)
        self.assertEqual(self.screen._progress.value(), 100)
        success.assert_called_once()
        warning.assert_not_called()

    def test_stopped_upload_shows_actual_progress_and_leaves_pending_products(self):
        calls, success, warning = self.run_ui_upload(stop_after_first=True)
        self.assertEqual(calls, [self.matches[0]])
        self.assertEqual(self.screen._run_report.counts['not_started'], 2)
        self.assertEqual(self.screen._progress.value(), 33)
        self.assertEqual(self.screen._run_report.outcome()[0], 'Run stopped by you')
        warning.assert_called_once()
        success.assert_not_called()

    def test_new_controls_translate_and_layout_stacks_on_small_windows(self):
        self.main.i18n.set_language('lt')
        self.screen.retranslate_ui()
        self.assertEqual(self.screen._products_toolbar.search.placeholderText(), 'Ieškoti prekės, SKU arba nuorodos')
        self.assertEqual(self.screen._open_report_button.text(), 'Vykdymo ataskaita')
        self.screen._workspace.set_compact(True)
        self.assertEqual(self.screen._workspace.sidebar.minimumWidth(), 0)
        self.screen._workspace.set_compact(False)
        self.assertEqual(self.screen._workspace.sidebar.minimumWidth(), 360)


class KrossWorkerContractTests(unittest.TestCase):
    def test_repair_refreshes_all_pairs_before_the_first_upload(self):
        matches = tuple(KrossMatch(f'SKU{i}', 'local_ready') for i in range(2))
        calls = []
        service = Mock()
        service.refresh_local_tables.side_effect = lambda targets, **kw: calls.append(('refresh', targets))
        service.upload_and_save.side_effect = lambda match, *args, **kw: (
            calls.append(('upload', match)) or result(match, options=kw['options']))
        worker = KrossUploadWorker(lambda: service, matches, Path('packages'),
            KrossWorkflowOptions.only('geometry', 'size_tables', 'save'), refresh_tables=True)
        worker.run()
        self.assertEqual(calls, [('refresh', matches), ('upload', matches[0]), ('upload', matches[1])])

    def test_upload_order_options_recovery_and_stage_notifications_are_preserved(self):
        matches = tuple(KrossMatch(f'SKU{i}', 'found') for i in range(3))
        options = KrossWorkflowOptions.only('brand', 'save')
        service = Mock()
        calls, events, results = [], [], []
        def upload(match, root, *, options, progress):
            calls.append((match, root, options))
            progress.stage_changed('brand', 'running')
            progress('Setting brand to KROSS')
            progress.stage_changed('brand', 'done')
            return result(match, success=match is not matches[0], options=options)
        service.upload_and_save.side_effect = upload
        service.recover_after_failed_upload.return_value = True
        worker = KrossUploadWorker(lambda: service, matches, Path('packages'), options)
        worker.product_started.connect(lambda match: events.append(match.sku))
        worker.stage_changed.connect(lambda match, stage, state, detail: events.append((match.sku, stage, state)))
        worker.item_finished.connect(results.append)
        worker.run()
        self.assertEqual([entry[0] for entry in calls], list(matches))
        self.assertTrue(all(entry[2] is options for entry in calls))
        self.assertEqual(len(results), 3)
        self.assertEqual(events[0], matches[0].sku)
        self.assertIn((matches[0].sku, 'brand', 'done'), events)
        service.prepare_upload_batch.assert_called_once()
        service.recover_after_failed_upload.assert_called_once()

    def test_filter_and_pasted_collectors_keep_original_service_calls(self):
        service = Mock()
        service.collect_filtered.return_value = KrossDiscoveryResult(())
        service.collect_inputs.return_value = KrossDiscoveryResult(())
        options = KrossCollectionOptions.only('description_source')
        spec = PimboFilterSpec()
        filtered = KrossCollectionWorker(lambda: service, spec, Path('packages'), options)
        pasted = KrossSkuCollectionWorker(lambda: service, ('SKU1',), Path('packages'), options)
        filtered.run()
        pasted.run()
        self.assertEqual(service.collect_filtered.call_args.args, (spec, Path('packages')))
        self.assertIs(service.collect_filtered.call_args.kwargs['options'], options)
        self.assertEqual(service.collect_inputs.call_args.args, (('SKU1',), Path('packages')))
        self.assertIs(service.collect_inputs.call_args.kwargs['options'], options)

    def test_shared_orbea_report_keeps_orbea_stage_names(self):
        match = SimpleNamespace(sku='U123', local_folder='', pimbo_product_id='', pimbo_product_name='', orbea_product_name='Orbea Rise')
        report = OrbeaRunReport((match,), KrossWorkflowOptions.only('description_source'))
        report.stage_changed(match, 'description_source', 'running')
        self.assertIn('Paste Orbea description', report.entries[-1].text())
        self.assertNotIn('KROSS', report.entries[-1].text())


if __name__ == '__main__':
    unittest.main()
