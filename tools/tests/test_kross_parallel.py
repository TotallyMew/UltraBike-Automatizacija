"""Concurrent KROSS execution with isolated fake browsers; no live writes."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, get_ident
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from GUI_Qt.kross.parallel import KrossBrowserPool, collection_tasks, upload_tasks
from GUI_Qt.kross.workers import KrossCollectionWorker, KrossSkuCollectionWorker, KrossUploadWorker
from Managers.PimboProductEditor import PimPreparationResult, PimPreparationStatus, PimAutomationError
from tools.kross_automation import (
    KrossAutomationService, KrossCollectionOptions, KrossCollectionTarget,
    KrossMatch, KrossPimboProduct, KrossProductData, KrossUploadResult, KrossWorkflowOptions,
)
from tools.orbea_automation.models import PimboFilterSpec
from tools.supplier_upload import SupplierUploadWorkflow


class Pool:
    def __init__(self, drivers):
        self.drivers, self.closed, self.preserved = drivers, False, []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True

    def preserve(self, driver):
        self.preserved.append(driver)


def saved(match, options):
    return KrossUploadResult(match, PimPreparationResult(match.sku, match.pimbo_product_id,
        status=PimPreparationStatus.SAVED_AUTOMATICALLY), options=options,
        completed_stages=options.selected_stages)


class ParallelKrossTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.drivers = (object(), object())
        self.pool = Pool(self.drivers)
        self.pools = []

        def pool_factory(count, log, stopped):
            self.pools.append(count)
            self.pool.drivers = self.drivers[:count]
            return self.pool
        self.pool_factory = pool_factory

    def run_worker(self, worker):
        errors, completed = [], []
        worker.failed.connect(errors.append)
        signal = worker.succeeded if hasattr(worker, 'succeeded') else worker.completed
        signal.connect(lambda *args: completed.append(args))
        worker.run()
        self.app.processEvents()
        return errors, completed

    def test_collection_searches_variants_in_order_on_separate_browsers(self):
        products = tuple(KrossPimboProduct(str(i), f'Bike {i}', f'pimbo/{i}', '',
            (f'MISS{i}', f'KRFOUND{i}', f'UNUSED{i}')) for i in range(2))
        barrier = Barrier(2, timeout=5)
        calls, owners, services = {}, {}, {}

        def factory(driver=None):
            driver = self.drivers[0] if driver is None else driver
            catalog = Mock()
            calls[driver] = []

            def search(sku):
                owners.setdefault(driver, get_ident())
                self.assertEqual(owners[driver], get_ident())
                calls[driver].append(sku)
                if sku.startswith('MISS'):
                    barrier.wait()
                    return '', ''
                return 'https://kross.pl/' + sku, sku
            catalog.find_product_url.side_effect = search
            catalog.fetch_product.side_effect = lambda url: KrossProductData(url, 'Bike', '<p>Source</p>', '', ())
            service = KrossAutomationService(driver, public_catalog=catalog,
                pimbo_scanner_factory=lambda driver: SimpleNamespace(scan_products=lambda *a, **k: products))
            services[driver] = service
            return service

        worker = KrossCollectionWorker(factory, PimboFilterSpec(), self.root,
            KrossCollectionOptions.only('description_source'), browser_count=2,
            browser_pool_factory=self.pool_factory)
        errors, completed = self.run_worker(worker)
        self.assertEqual(errors, [])
        matches = completed[0][0].matches
        self.assertEqual([match.sku for match in matches], ['KRFOUND0', 'KRFOUND1'])
        self.assertEqual([match.variant_skus for match in matches], [p.variant_skus for p in products])
        self.assertTrue(all(match.status == 'collected' for match in matches))
        self.assertEqual(sorted(calls.values()), [['MISS0', 'KRFOUND0'], ['MISS1', 'KRFOUND1']])
        self.assertEqual(len(set(owners.values())), 2)
        self.assertTrue(self.pool.closed)
        self.assertTrue(all((Path(m.local_folder) / 'kross-product.json').is_file() for m in matches))

    def test_grouping_keeps_shared_variant_aliases_and_products_in_one_task(self):
        products = (
            KrossPimboProduct('one', '', '', '', ('A', 'B')),
            KrossPimboProduct('two', '', '', '', ('B', 'C')),
            KrossPimboProduct('two', '', '', '', ('D',)),
            KrossPimboProduct('other', '', '', '', ('E',)),
        )
        self.assertEqual(collection_tasks(products, False), ((0, 1, 2), (3,)))
        matches = tuple(KrossMatch(p.variant_skus[0], 'found', pimbo_product_id=p.product_id,
                                   variant_skus=p.variant_skus) for p in products)
        self.assertEqual([len(group) for _, group in upload_tasks(matches)], [3, 1])
        targets = (KrossCollectionTarget('A', 'https://kross.pl/a'),
                   KrossCollectionTarget('', 'https://kross.pl/a/'), KrossCollectionTarget('B'))
        self.assertEqual(collection_tasks(targets, True), ((0, 1), (2,)))

    def test_pasted_collection_returns_finished_packages_after_stop(self):
        barrier = Barrier(2, timeout=5)

        def factory(driver=None):
            catalog = Mock()
            def search(sku):
                barrier.wait()
                worker.request_stop()
                return 'https://kross.pl/' + sku, sku
            catalog.find_product_url.side_effect = search
            catalog.fetch_product.side_effect = lambda url: KrossProductData(url, 'Bike', '<p>Source</p>', '', ())
            return KrossAutomationService(driver, public_catalog=catalog)
        worker = KrossSkuCollectionWorker(factory, ('SKU1', 'SKU2', 'SKU3'), self.root,
            KrossCollectionOptions.only('description_source'), browser_count=2,
            browser_pool_factory=self.pool_factory)
        errors, completed = self.run_worker(worker)
        self.assertEqual(errors, [])
        matches = completed[0][0].matches
        self.assertEqual([match.sku for match in matches], ['SKU1', 'SKU2'])
        self.assertTrue(all(match.status == 'collected' for match in matches))
        self.assertTrue(self.pool.closed)

    def upload_worker(self, upload, *, count=3, refresh=False):
        options = KrossWorkflowOptions.only('brand', 'save')
        matches = tuple(KrossMatch(f'SKU{i}', 'found', pimbo_product_id=str(i),
                                  pimbo_product_url=f'pimbo/{i}', kross_url=f'kross/{i}') for i in range(count))
        services = {}

        def factory(driver=None):
            driver = self.drivers[0] if driver is None else driver
            service = Mock()
            service.upload_and_save.side_effect = lambda match, root, **kwargs: upload(service, match, options)
            service.recover_after_failed_upload.return_value = True
            services[driver] = service
            return service
        worker = KrossUploadWorker(factory, matches, self.root, options,
            browser_count=2, browser_pool_factory=self.pool_factory, refresh_tables=refresh)
        return worker, services

    def test_stop_finishes_two_active_uploads_and_leaves_third_pending(self):
        barrier = Barrier(2, timeout=5)

        def upload(service, match, options):
            barrier.wait()
            worker.request_stop()
            return saved(match, options)
        worker, services = self.upload_worker(upload)
        errors, completed = self.run_worker(worker)
        self.assertEqual(errors, [])
        self.assertEqual(len(completed), 1)
        self.assertEqual(len(worker.results), 2)
        self.assertTrue(all(result.succeeded for result in worker.results))
        self.assertEqual(len(services), 2)
        self.assertTrue(self.pool.closed)

    def test_failed_recovery_preserves_browser_and_stops_pending_work(self):
        barrier = Barrier(2, timeout=5)

        def upload(service, match, options):
            barrier.wait()
            service.recover_after_failed_upload.return_value = False
            return KrossUploadResult(match, PimPreparationResult(match.sku,
                match.pimbo_product_id, status=PimPreparationStatus.FAILED, error='Upload failed'), options=options)
        worker, services = self.upload_worker(upload)
        errors, completed = self.run_worker(worker)
        self.assertEqual(len(worker.results), 2)
        self.assertTrue(errors)
        self.assertEqual(len(completed), 1)
        self.assertTrue(self.pool.preserved)
        self.assertTrue(self.pool.closed)

    def test_failed_table_refresh_blocks_all_parallel_uploads(self):
        worker, services = self.upload_worker(lambda s, m, o: saved(m, o), refresh=True)
        factory = worker.service_factory

        def fail_refresh(driver=None):
            service = factory(driver)
            service.refresh_local_tables.side_effect = RuntimeError('Table download failed')
            return service
        worker.service_factory = fail_refresh
        errors, _ = self.run_worker(worker)
        self.assertIn('Table download failed', errors[0])
        self.assertEqual(self.pools, [])
        for service in services.values():
            service.upload_and_save.assert_not_called()

    def test_late_resolved_product_identity_is_claimed_before_editor_writes(self):
        from GUI_Qt.orbea.browser_pool import ProductClaims
        claims = ProductClaims()
        match = KrossMatch('A', 'found', pimbo_product_id='same')
        one, two = KrossAutomationService(None), KrossAutomationService(None)
        one._parallel_product_claim = lambda product_id: claims.claim(product_id, 'one')
        two._parallel_product_claim = lambda product_id: claims.claim(product_id, 'two')
        with patch.object(SupplierUploadWorkflow, '_open_editor') as open_editor:
            one._open_editor(match)
            with self.assertRaises(PimAutomationError):
                two._open_editor(replace(match, sku='B'))
            open_editor.assert_called_once()

    def test_public_pool_needs_no_credentials_and_closes_only_extra_windows(self):
        main = SimpleNamespace(driver=Mock(), settings=None)
        extra, manager = Mock(), Mock()
        manager.sessions = [SimpleNamespace(driver=extra)]
        manager.initialize_pool.return_value = True
        with KrossBrowserPool(main, 2, log=lambda message: None, stopped=lambda: False,
                              public=True, manager_factory=lambda **kwargs: manager) as pool:
            self.assertEqual(pool.drivers, (main.driver, extra))
        manager.shutdown_all.assert_called_once()
        main.driver.quit.assert_not_called()

    def test_public_pool_initialization_failure_cleans_up(self):
        main = SimpleNamespace(driver=Mock(), settings=None)
        manager = Mock()
        manager.initialize_pool.return_value = False
        manager.sessions = []
        pool = KrossBrowserPool(main, 3, log=lambda message: None, stopped=lambda: False,
                                public=True, manager_factory=lambda **kwargs: manager)
        with self.assertRaisesRegex(RuntimeError, 'Could not open'):
            pool.__enter__()
        manager.shutdown_all.assert_called_once()
        main.driver.quit.assert_not_called()

    def test_screen_restores_browser_count_and_locks_it_during_a_run(self):
        from PySide6.QtWidgets import QWidget
        from GUI_Qt.i18n import I18nManager
        from GUI_Qt.screens.KrossScreen import KrossScreen
        values = {'kross_browser_count': 3}
        main = QWidget()
        main.i18n, main.driver = I18nManager(), None
        main.settings = SimpleNamespace(get=lambda key, default=None: values.get(key, default),
                                        set=lambda key, value: values.__setitem__(key, value))
        screen = KrossScreen(main)
        try:
            self.assertEqual(screen._browser_count.currentData(), 3)
            screen._browser_count.setCurrentIndex(1)
            self.assertEqual(values['kross_browser_count'], 2)
            screen._collection_worker = SimpleNamespace(_stop_requested=False, browser_count=2)
            screen._update_action_state()
            self.assertFalse(screen._browser_count.isEnabled())
        finally:
            screen._collection_worker = None
            screen.shutdown()
            screen.deleteLater()
            main.deleteLater()


if __name__ == '__main__':
    unittest.main()
