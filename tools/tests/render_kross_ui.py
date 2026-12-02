"""Render the KROSS UI offscreen for layout review; no live service is used."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtTest import QTest
from qfluentwidgets import setTheme, Theme

from GUI_Qt.i18n import I18nManager
from GUI_Qt.screens.KrossScreen import KrossScreen
from Managers.PimboProductEditor import PimPreparationResult, PimPreparationStatus
from tools.kross_automation import KrossMatch, KrossUploadResult, KrossWorkflowOptions
from tools.kross_automation.run_report import KrossRunReport


def main():
    app = QApplication([])
    # Windows' offscreen QPA does not discover system fonts automatically.
    for name in ('segoeui.ttf', 'segoeuib.ttf', 'consola.ttf'):
        path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / name
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    app.setFont(QFont('Segoe UI', 10))
    main = QWidget()
    main.i18n, main.settings, main.driver = I18nManager(), None, None
    screen = KrossScreen(main)
    matches = tuple(KrossMatch('KRTEST000000' + str(i), 'collected',
        pimbo_product_name=f'KROSS {model} MY27 / Graphite/Silver Matte / bicycle',
        kross_product_name=model, variant_skus=('KRTEST000000' + str(i),),
        local_folder=f'C:/KROSS/KRTEST000000{i}')
        for i, model in enumerate(('Trans T500', 'Alta 2.0', 'Evado C400', 'Trans T500')))
    screen._populate_table(matches)
    screen._log_message('Loaded 4 local KROSS packages. Select products and upload stages.')
    directory = Path('output/kross-ui-review')
    directory.mkdir(parents=True, exist_ok=True)
    for width, name in ((1460, 'wide'), (850, 'compact')):
        screen.resize(width, 1050)
        screen.show()
        app.processEvents()
        QTest.qWait(180)
        screen.grab().save(str(directory / f'kross-{name}.png'))
    report = KrossRunReport(matches, KrossWorkflowOptions())
    screen._run_report = report
    report.start_product(matches[0])
    report.stage_changed(matches[0], 'product_photos', 'running')
    report.add_result(KrossUploadResult(matches[0], PimPreparationResult(matches[0].sku,
        status=PimPreparationStatus.SAVED_AUTOMATICALLY), completed_stages=report.selected_stages))
    report.start_product(matches[1])
    report.stage_changed(matches[1], 'description_source', 'failed', 'Description verification failed: retained HTML differs')
    report.add_result(KrossUploadResult(matches[1], PimPreparationResult(matches[1].sku,
        error='Description verification failed', warnings=('Description source: retained HTML differs',))))
    report.finish(stop_requested=True)
    screen._report_controller.show()
    app.processEvents()
    screen._report_controller.dialog.grab().save(str(directory / 'kross-report.png'))
    screen._report_controller.dialog.hide()
    screen.resize(1460, 1050)
    setTheme(Theme.DARK)
    QTest.qWait(200)
    screen.grab().save(str(directory / 'kross-dark.png'))
    print(directory.resolve())


if __name__ == '__main__':
    main()
