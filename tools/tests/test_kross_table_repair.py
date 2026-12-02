"""Clipped captures and failed refreshes must never clear PIMBO galleries."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
from io import BytesIO
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from Managers.PimboProductEditor import PimAutomationError, PimPreparationResult, PimPreparationStatus, PimboProductEditor
from tools.kross_automation import KrossAutomationService, KrossCollectionOptions, KrossMatch, KrossProductData, KrossWorkflowOptions
from tools.kross_automation.dimensions import capture_kross_dimensions_table, _capture_full_table
from tools.kross_automation.table_packages import validate_table_package, write_table_manifest
from GUI_Qt.kross.workers import KrossUploadWorker


URL = 'https://kross.pl/trans-t500-fioletowy-czarny-matowy'
METRICS = dict(tableWidth=1200, tableHeight=1100, sizeChartHeight=100,
               labels=['SIZE', 'HEIGHT (CM)', 'WHEEL SIZE', 'WEIGHT (KG)'])


def pair(folder):
    Image.new('RGB', (1200, 1100), 'white').save(folder / 'dimensions-table.png')
    Image.new('RGB', (1200, 100), 'white').save(folder / 'size-height-table.png')
    write_table_manifest(folder, URL, METRICS)


class KrossTableCaptureTests(unittest.TestCase):
    def test_firefox_full_page_crop_accounts_for_display_scaling(self):
        driver = Mock(capabilities={'browserName': 'firefox'})
        driver.execute_script.return_value = dict(METRICS, x=100, y=200, pixelRatio=1.25)
        page = Image.new('RGB', (1800, 1800), 'white')
        draw = ImageDraw.Draw(page)
        draw.rectangle((125, 250, 1624, 1624), fill=(0, 128, 0))
        stream = BytesIO()
        page.save(stream, 'PNG')
        driver.get_full_page_screenshot_as_png.return_value = stream.getvalue()
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'capture.png'
            _capture_full_table(driver, Mock(), target)
            with Image.open(target) as image:
                self.assertEqual(image.size, (1200, 1100))
                self.assertEqual(image.getpixel((10, 10)), (0, 128, 0))
                self.assertEqual(image.getpixel((1190, 1090)), (0, 128, 0))
        driver.execute_cdp_cmd.assert_not_called()

    @unittest.skipUnless(os.environ.get('ULTRABIKE_TEST_CHROMEDRIVER'), 'requires an explicit local ChromeDriver')
    def test_real_browser_captures_rows_and_columns_outside_viewport(self):
        from selenium import webdriver
        from selenium.webdriver.chrome.service import Service

        options = webdriver.ChromeOptions()
        options.add_argument('--headless=new')
        options.add_argument('--window-size=900,700')
        options.add_argument('--force-device-scale-factor=1.25')
        driver = webdriver.Chrome(service=Service(os.environ['ULTRABIKE_TEST_CHROMEDRIVER']), options=options)
        self.addCleanup(driver.quit)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            labels = ['ROZMIAR', 'WZROST'] + [f'MEASUREMENT {index}' for index in range(18)]
            rows = ''.join('<tr><td>' + label + '</td><td>123</td><td>456</td></tr>' for label in labels)
            fixture = folder / 'fixture.html'
            fixture.write_text('''<!doctype html><meta charset="utf-8"><style>
                body { height:700px; overflow:hidden; margin:0 }
                .wrapper { max-height:500px; overflow:hidden }
                table { width:1800px; border-collapse:collapse; background:white }
                tr { height:60px } td { padding:0 }
                tr:first-child { background:rgb(0,128,0) }
                tr:last-child { background:rgb(34,68,102) }
                </style><div style="height:1200px"></div><div class="wrapper">
                <div class="dimensions-table"><table><tbody>''' + rows + '</tbody></table></div></div>', encoding='utf-8')
            url = fixture.as_uri()
            dimensions = capture_kross_dimensions_table(driver, url, folder / 'dimensions-table.png')
            self.assertGreater(dimensions[0], 900)
            self.assertGreater(dimensions[1], 700)
            with Image.open(folder / 'dimensions-table.png') as image:
                self.assertEqual(image.getpixel((image.width - 10, 10)), (0, 128, 0))
                self.assertEqual(image.getpixel((image.width - 10, image.height - 10)), (34, 68, 102))
            with Image.open(folder / 'size-height-table.png') as image:
                self.assertEqual(image.height, 120)
                self.assertEqual(image.getpixel((image.width - 10, 10)), (0, 128, 0))
            validate_table_package(folder, url)

    def test_legacy_and_modified_files_cannot_pass_preflight(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            Image.new('RGB', (1200, 914)).save(folder / 'dimensions-table.png')
            with self.assertRaisesRegex(ValueError, 'redownloading'):
                validate_table_package(folder, URL)
            pair(folder)
            validate_table_package(folder, URL)
            Image.new('RGB', (1200, 914)).save(folder / 'dimensions-table.png')
            with self.assertRaisesRegex(ValueError, 'incomplete or changed'):
                validate_table_package(folder, URL)

    def test_wrong_source_cannot_pass_preflight(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            pair(folder)
            with self.assertRaisesRegex(ValueError, 'source does not match'):
                validate_table_package(folder, 'https://kross.pl/another-bike')

    def test_height_clipping_keeps_previous_pair_and_manifest(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            pair(folder)
            previous = {p.name: p.read_bytes() for p in folder.iterdir()}
            driver = Mock(current_url=URL)
            container = Mock()
            driver.execute_script.return_value = dict(ok=True, tableWidth=1200, captureWidth=1200)
            def clipped(driver, table, path):
                Image.new('RGB', (1200, 914)).save(path)
                return METRICS
            module = 'tools.kross_automation.dimensions.'
            with patch(module + '_ready_table_containers', return_value=[container]), \
                 patch(module + '_wait_for_container', return_value=container), \
                 patch(module + '_dismiss_cookie_consent'), patch(module + '_activate_dimensions_section'), \
                 patch(module + '_wait_for_fonts'), patch(module + 'time.sleep'), \
                 patch(module + '_capture_full_table', side_effect=clipped):
                with self.assertRaisesRegex(RuntimeError, 'clipped or scaled'):
                    capture_kross_dimensions_table(driver, URL, folder / 'dimensions-table.png')
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, previous)


class KrossTableRepairTests(unittest.TestCase):
    def make_package(self, folder, sku):
        folder.mkdir()
        match = KrossMatch(sku, 'local_ready', kross_url=URL, local_folder=str(folder))
        product = KrossProductData(URL, 'TRANS T500', '<p>Keep description</p>', 'Keep specs', ())
        KrossAutomationService._write_package(folder, match, product,
            KrossCollectionOptions(), ())
        return match

    def test_refresh_preserves_other_sources_and_resumes_verified_pairs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            match = self.make_package(root / 'SKU1', 'SKU1')
            folder = Path(match.local_folder)
            previous = {p.name: p.read_bytes() for p in folder.iterdir()}
            catalog = Mock()
            catalog.capture_dimensions.side_effect = lambda product, path, **kw: (pair(path.parent) or path)
            service = KrossAutomationService(None, public_catalog=catalog)
            service.refresh_local_tables((match,))
            service.refresh_local_tables((match,))
            catalog.capture_dimensions.assert_called_once()
            for name, content in previous.items():
                self.assertEqual((folder / name).read_bytes(), content)

    def test_failed_download_stops_all_uploads_after_attempting_all_pairs(self):
        service = Mock()
        service.refresh_local_tables.side_effect = PimAutomationError('download failed')
        worker = KrossUploadWorker(lambda: service, (KrossMatch('SKU1', 'local_ready'),), Path('packages'),
            KrossWorkflowOptions.only('geometry', 'size_tables', 'save'), refresh_tables=True)
        errors = []
        worker.failed.connect(errors.append)
        worker.run()
        service.upload_and_save.assert_not_called()
        self.assertIn('download failed', errors[0])

    def test_service_attempts_other_downloads_but_reports_failure(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            matches = tuple(self.make_package(root / sku, sku) for sku in ('SKU1', 'SKU2'))
            catalog = Mock()
            def capture(product, path, **kw):
                if path.parent.name == 'SKU1':
                    raise RuntimeError('network failed')
                pair(path.parent)
                return path
            catalog.capture_dimensions.side_effect = capture
            service = KrossAutomationService(None, public_catalog=catalog)
            with self.assertRaisesRegex(PimAutomationError, 'No PIMBO tables were replaced'):
                service.refresh_local_tables(matches)
            self.assertEqual(catalog.capture_dimensions.call_count, 2)
            validate_table_package(Path(matches[1].local_folder), URL)

    def test_table_upload_replaces_both_groups_and_runs_no_unselected_stages(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory) / 'SKU'
            match = self.make_package(folder, 'SKU')
            pair(folder)
            resolved = replace(match, status='pimbo_found', pimbo_product_id='product-1',
                pimbo_product_url='https://pim.bo.ultrabike.lt/dashboard/products/product-1')
            editor = Mock(spec=PimboProductEditor)
            base = PimPreparationResult('SKU', 'product-1', status=PimPreparationStatus.NO_CHANGES)
            editor.begin.return_value = base
            editor.finish.side_effect = lambda result, **kw: replace(result,
                status=PimPreparationStatus.SAVED_AUTOMATICALLY, changed_fields=tuple(kw['changed_fields']))
            client = Mock()
            client.find_by_variant_sku.return_value = resolved
            service = KrossAutomationService(SimpleNamespace(current_url=resolved.pimbo_product_url),
                pimbo_client_factory=Mock(return_value=client), editor_factory=Mock(return_value=editor))
            result = service.upload_and_save(match, options=KrossWorkflowOptions.only('size_tables', 'geometry', 'save'))
            self.assertTrue(result.succeeded, result.preparation.error)
            editor.upload_geometry_images.assert_called_once_with((folder / 'dimensions-table.png',),
                skip_if_present=False, replace_existing=True)
            editor.upload_size_table_images.assert_called_once_with((folder / 'size-height-table.png',),
                skip_if_present=False, replace_existing=True)
            editor.prepare_product_photo_upload.assert_not_called()
            editor.set_specifications.assert_not_called()
            editor.generate_description.assert_not_called()


if __name__ == '__main__':
    unittest.main()
