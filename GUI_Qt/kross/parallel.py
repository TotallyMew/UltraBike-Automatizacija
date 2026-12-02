"""KROSS queues: one service and browser owner per active product."""
from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path

from tools.pimbo_automation.browser_pool import (
    BrowserTaskQueue, PackageLocks, PimboBrowserPool, ProductClaims,
    PublicBrowserPool, grouped_indexes,
)
from Managers.PimboProductEditor import PimPreparationResult, PimPreparationStatus
from tools.kross_automation import KrossDiscoveryResult, KrossMatch, normalize_sku, parse_collection_targets


class KrossBrowserPool(PublicBrowserPool):
    """Public collection windows need no Pimbo credentials."""
    supplier_label = "KROSS"


def collection_tasks(items, manual):
    """Keep every Pimbo bicycle's variants, including shared aliases, together."""
    def resources(item):
        if manual:
            return (('sku', normalize_sku(item.sku)), ('url', item.url.rstrip('/')))
        return (('product', item.product_id), *(('sku', normalize_sku(sku)) for sku in item.variant_skus))
    return grouped_indexes(items, resources)


def upload_tasks(matches):
    from tools.supplier_upload import SupplierUploadWorkflow

    def resources(match):
        product_id = match.pimbo_product_id or SupplierUploadWorkflow._pimbo_product_id(match.pimbo_product_url)
        folder = str(Path(match.local_folder).resolve()).casefold() if match.local_folder else ''
        return (('product', product_id), ('package', folder),
                *(('sku', normalize_sku(sku)) for sku in (match.sku, *match.variant_skus)))
    return tuple((indexes[0], tuple(matches[index] for index in indexes))
                 for indexes in grouped_indexes(matches, resources))


def bound_services(factory, primary, drivers):
    services = {id(drivers[0]): primary}
    for driver in drivers[1:]:
        service = factory(driver)
        if any(service is other for other in services.values()):
            raise RuntimeError('Each KROSS browser must have its own service')
        services[id(driver)] = service
    return services


def collect_parallel(worker, primary, *, manual=False):
    items = (parse_collection_targets(worker.inputs) if manual else
             primary.pimbo_scanner_factory(primary.pimbo_driver).scan_products(
                 worker.filters, progress=worker._scan_progress, log=worker.log_message.emit))
    items = tuple(items)
    if not items or worker._stop_requested:
        return KrossDiscoveryResult(())
    if worker.browser_pool_factory is None:
        raise RuntimeError('Parallel KROSS collection requires a browser pool')
    tasks = collection_tasks(items, manual)
    queue = BrowserTaskQueue(tasks, lambda: worker._stop_requested)
    packages, lock, results = PackageLocks(), threading.Lock(), {}
    worker.output_root.mkdir(parents=True, exist_ok=True)
    with worker.browser_pool_factory(min(worker.browser_count, len(tasks)),
                                    worker.log_message.emit, queue.is_cancelled) as pool:
        services = bound_services(worker.service_factory, primary, pool.drivers)
        for service in services.values():
            service.collection_package_locks = packages

        def execute(number, driver, indexes):
            service = services[id(driver)]
            for index in indexes:
                if queue.is_cancelled():
                    return
                item = items[index]
                label = item.label if manual else item.product_name or item.visible_code
                log = lambda message: worker.log_message.emit(f'[Browser {number} · {label}] {message}')
                log('Collecting KROSS data')
                try:
                    result = (service.collect_inputs((item,), worker.output_root, options=worker.options, log=log)
                              if manual else service._collect_products((item,), worker.output_root,
                                                                       worker.options, log=log))
                except Exception as error:
                    result = KrossDiscoveryResult((KrossMatch(
                        (item.sku or item.url) if manual else (item.variant_skus[0] if item.variant_skus else item.visible_code),
                        'error', note=str(error),
                        pimbo_product_id='' if manual else item.product_id,
                        pimbo_product_name='' if manual else item.product_name,
                        pimbo_product_url='' if manual else item.product_url,
                        variant_skus=(item.sku,) if manual and item.sku else (() if manual else item.variant_skus)),))
                with lock:
                    results[index] = result.matches
                    worker.progress_changed.emit(len(results), len(items), f'[Browser {number}] Collected {label}')

        queue.run(pool.drivers, execute)
        if queue.errors:
            raise RuntimeError(' | '.join(queue.errors))
    return KrossDiscoveryResult(tuple(match for index in sorted(results) for match in results[index]))


def upload_parallel(worker):
    if not worker.options.allows_multiple_products:
        raise ValueError('A run without Save can target only one PIMBO product at a time')
    if worker.browser_pool_factory is None:
        raise RuntimeError('Parallel KROSS uploads require an authenticated browser pool')
    primary = worker.service_factory()
    primary.prepare_upload_batch(worker.matches, progress=worker.progress_changed.emit)
    if worker.refresh_tables:
        primary.refresh_local_tables(worker.matches, progress=worker.progress_changed.emit,
                                     cancelled=lambda: worker._stop_requested)
    tasks = upload_tasks(worker.matches)
    queue = BrowserTaskQueue(tasks, lambda: worker._stop_requested)
    claims, lock = ProductClaims(), threading.Lock()
    with worker.browser_pool_factory(min(worker.browser_count, len(tasks)),
                                    worker.progress_changed.emit, queue.is_cancelled) as pool:
        services = bound_services(worker.service_factory, primary, pool.drivers)
        for driver in pool.drivers:
            try:
                services[id(driver)].prepare_upload_batch(worker.matches, progress=worker.progress_changed.emit)
            except Exception:
                pool.preserve(driver)
                raise

        def execute(number, driver, task):
            key, matches = task
            service = services[id(driver)]
            service._parallel_product_claim = lambda product_id: claims.claim(product_id, key)
            for match in matches:
                if queue.is_cancelled():
                    return
                service._upload_target = match
                worker.product_started.emit(match)

                class Progress:
                    def __call__(self, message):
                        worker.progress_changed.emit(f'[Browser {number} · {match.sku}] {message}')

                    def stage_changed(self, stage, state, detail=''):
                        worker.stage_changed.emit(match, stage, state, str(detail))

                progress = Progress()
                try:
                    result = service.upload_and_save(match, worker.output_root,
                                                     options=worker.options, progress=progress)
                except Exception as error:
                    target = service._upload_target
                    result = worker.result_type(target, PimPreparationResult(
                        target.sku, target.pimbo_product_id, status=PimPreparationStatus.FAILED,
                        final_url=target.pimbo_product_url, error=str(error)), options=worker.options)
                with lock:
                    worker.results.append(result)
                    worker.item_finished.emit(result)
                if not result.succeeded:
                    try:
                        recovered = service.recover_after_failed_upload(result.match, progress=progress)
                    except Exception:
                        recovered = False
                    if not recovered:
                        queue.fatal.set()
                        pool.preserve(driver)
                        raise RuntimeError(f'Browser {number}: could not safely recover {match.sku}; remaining products were not started')

        queue.run(pool.drivers, execute)
        if queue.errors:
            raise RuntimeError(' | '.join(queue.errors))
