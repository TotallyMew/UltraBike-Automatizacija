"""The failed-row diff action works for current and reloaded KROSS results."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QWidget

from GUI_Qt.screens.KrossScreen import KrossScreen
from Managers.PimboProductEditor import PimPreparationResult, PimPreparationStatus
from tools.kross_automation import KrossMatch, KrossUploadResult
from Utilities.UploadResultsReport import result_record


class DescriptionDiffActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_failed_row_opens_report_and_saved_result_keeps_action_available(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            report = folder / 'description-diff.html'
            report.write_text('<html>Diagnostic diff</html>', encoding='utf-8')
            main = QWidget()
            main.i18n = SimpleNamespace(tr=lambda key, **kwargs: key)
            main.settings, main.driver = None, None
            screen = KrossScreen(main)
            match = KrossMatch('KRAL2Z28X54M009338', 'collected', local_folder=directory)
            screen._populate_table((match,))
            screen._table.selectRow(0)
            self.assertFalse(screen._description_diff_button.isEnabled())
            result = KrossUploadResult(match, PimPreparationResult(
                match.sku, status=PimPreparationStatus.FAILED,
                error='Description verification failed', description_diff={'report_path': str(report)}))
            screen._on_upload_result(result)
            screen._update_action_state()
            self.assertTrue(screen._description_diff_button.isEnabled())
            with patch('GUI_Qt.screens.KrossScreen.QDesktopServices.openUrl') as open_url:
                screen._description_diff_button.click()
                self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()), report.resolve())
            (folder / 'kross-upload-result.json').write_text(json.dumps(result_record(result)), encoding='utf-8')
            screen._upload_results.clear()
            self.assertEqual(screen._selected_description_diff(), report)
            screen.deleteLater()
            main.deleteLater()


if __name__ == '__main__':
    unittest.main()
