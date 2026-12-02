"""Background workers for the KROSS automation screen."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable

from PySide6.QtCore import QThread, Signal

from Managers.PimboProductEditor import PimPreparationResult, PimPreparationStatus
from tools.kross_automation import (
    KrossCollectionOptions,
    KrossMatch,
    KrossUploadResult,
    KrossWorkflowOptions,
)
from tools.orbea_automation import PimboFilterSpec


class KrossFilterWorker(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, service_factory: Callable[[], Any]) -> None:
        super().__init__()
        self.service_factory = service_factory

    def run(self) -> None:
        try:
            self.loaded.emit(self.service_factory().discover_filter_options())
        except Exception as error:
            self.failed.emit(str(error))


class KrossCollectionWorker(QThread):
    progress_changed = Signal(int, int, str)
    log_message = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        service_factory: Callable[[], Any],
        filters: PimboFilterSpec,
        output_root: Path,
        options: KrossCollectionOptions,
        *, browser_count=1, browser_pool_factory=None,
    ) -> None:
        super().__init__()
        self.service_factory = service_factory
        self.filters = filters
        self.output_root = Path(output_root)
        self.options = options
        self.browser_count = max(1, min(4, int(browser_count)))
        self.browser_pool_factory = browser_pool_factory
        self._stop_requested = False

    def request_stop(self) -> None:
        self._stop_requested = True
        self.requestInterruption()

    def run(self) -> None:
        try:
            service = self.service_factory()

            if self.browser_count > 1:
                from .parallel import collect_parallel
                self.succeeded.emit(collect_parallel(self, service))
                return

            def progress(current: int, total: int, message: str) -> None:
                if self._stop_requested:
                    raise RuntimeError("KROSS collection was stopped")
                self.progress_changed.emit(current, total, message)

            result = service.collect_filtered(
                self.filters,
                self.output_root,
                options=self.options,
                progress=progress,
                log=self.log_message.emit,
            )
            if not self._stop_requested:
                self.succeeded.emit(result)
        except Exception as error:
            if not self._stop_requested:
                self.failed.emit(str(error))

    def _scan_progress(self, current, total, message):
        if self._stop_requested:
            raise RuntimeError('KROSS collection was stopped')
        self.progress_changed.emit(current, total, message)


class KrossSkuCollectionWorker(QThread):
    """Collect local packages from pasted SKUs, URLs, or SKU/URL pairs."""

    progress_changed = Signal(int, int, str)
    log_message = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        service_factory: Callable[[], Any],
        inputs: Iterable[Any],
        output_root: Path,
        options: KrossCollectionOptions,
        *, browser_count=1, browser_pool_factory=None,
    ) -> None:
        super().__init__()
        self.service_factory = service_factory
        self.inputs = tuple(inputs)
        self.skus = self.inputs  # Compatibility with the original SKU-only worker.
        self.output_root = Path(output_root)
        self.options = options
        self.browser_count = max(1, min(4, int(browser_count)))
        self.browser_pool_factory = browser_pool_factory
        self._stop_requested = False

    def request_stop(self) -> None:
        self._stop_requested = True
        self.requestInterruption()

    def run(self) -> None:
        try:
            service = self.service_factory()

            if self.browser_count > 1:
                from .parallel import collect_parallel
                self.succeeded.emit(collect_parallel(self, service, manual=True))
                return

            def progress(current: int, total: int, message: str) -> None:
                if self._stop_requested:
                    raise RuntimeError("KROSS collection was stopped")
                self.progress_changed.emit(current, total, message)

            result = service.collect_inputs(
                self.inputs,
                self.output_root,
                options=self.options,
                progress=progress,
                log=self.log_message.emit,
            )
            if not self._stop_requested:
                self.succeeded.emit(result)
        except Exception as error:
            if not self._stop_requested:
                self.failed.emit(str(error))


class KrossDiscoveryWorker(QThread):
    progress_changed = Signal(int, int, str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, service_factory: Callable[[], Any], skus: Iterable[str]):
        super().__init__()
        self.service_factory = service_factory
        self.skus = tuple(skus)
        self._stop_requested = False

    def request_stop(self) -> None:
        self._stop_requested = True
        self.requestInterruption()

    def run(self) -> None:
        try:
            service = self.service_factory()

            def progress(current: int, total: int, message: str) -> None:
                if self._stop_requested:
                    raise RuntimeError("KROSS discovery was stopped")
                self.progress_changed.emit(current, total, message)

            result = service.discover(self.skus, progress=progress)
            if not self._stop_requested:
                self.succeeded.emit(result)
        except Exception as error:
            if not self._stop_requested:
                self.failed.emit(str(error))


class KrossUploadWorker(QThread):
    options_type = KrossWorkflowOptions
    result_type = KrossUploadResult
    progress_changed = Signal(str)
    item_finished = Signal(object)
    completed = Signal()
    failed = Signal(str)
    product_started = Signal(object)
    stage_changed = Signal(object, str, str, str)

    def __init__(
        self,
        service_factory: Callable[[], Any],
        matches: Iterable[KrossMatch],
        output_root: Path | None,
        options: KrossWorkflowOptions | None = None,
        *,
        refresh_tables: bool = False,
        browser_count=1,
        browser_pool_factory=None,
    ) -> None:
        super().__init__()
        self.service_factory = service_factory
        self.matches = tuple(matches)
        self.output_root = Path(output_root) if output_root is not None else None
        self.options = options or self.options_type()
        self.refresh_tables = refresh_tables
        self.browser_count = max(1, min(4, int(browser_count)))
        self.browser_pool_factory = browser_pool_factory
        self._stop_requested = False
        self.results = []
        self._batch_error = ""

    def request_stop(self) -> None:
        self._stop_requested = True
        self.requestInterruption()

    def run(self) -> None:
        try:
            if self.browser_count > 1 and len(self.matches) > 1:
                from .parallel import upload_parallel
                upload_parallel(self)
                return
            if len(self.matches) > 1 and not self.options.allows_multiple_products:
                raise ValueError(
                    "A run without Save can target only one PIMBO product at a time"
                )
            service = self.service_factory()
            prepare_batch = getattr(service, "prepare_upload_batch", None)
            if callable(prepare_batch):
                prepare_batch(self.matches, progress=self.progress_changed.emit)
            if self.refresh_tables:
                service.refresh_local_tables(self.matches, progress=self.progress_changed.emit,
                    cancelled=lambda: self._stop_requested)
            for index, match in enumerate(self.matches, start=1):
                if self._stop_requested:
                    break
                self.progress_changed.emit(
                    f"{index}/{len(self.matches)} — running selected stages for {match.sku}"
                )
                try:
                    result = self._upload_one(service, match)
                except Exception as error:
                    preparation = PimPreparationResult(
                        product_code=match.sku,
                        product_id=match.pimbo_product_id,
                        status=PimPreparationStatus.FAILED,
                        final_url=match.pimbo_product_url,
                        error=str(error),
                    )
                    result = self.result_type(match, preparation, options=self.options)
                self.results.append(result)
                self.item_finished.emit(result)
                if (
                    not result.succeeded
                    and index < len(self.matches)
                    and not self._stop_requested
                ):
                    self.progress_changed.emit(
                        f"{result.match.sku} failed; resetting PIMBO before the next product"
                    )
                    recovery_detail = "The open PIMBO product is not the verified failed product"
                    try:
                        recovered = service.recover_after_failed_upload(
                            result.match,
                            progress=self.progress_changed.emit,
                        )
                    except Exception as recovery_error:
                        recovered = False
                        recovery_detail = str(recovery_error)
                        self.progress_changed.emit(
                            f"Recovery after {result.match.sku} failed: {recovery_error}"
                        )
                    if not recovered:
                        self._batch_error = (
                            f"Batch stopped after {result.match.sku}: {recovery_detail}. "
                            f"Product error: {result.preparation.error or 'The selected steps did not complete'}. "
                            "Remaining products were not processed and can be retried."
                        )
                        self.failed.emit(self._batch_error)
                        break
        except Exception as error:
            self._batch_error = str(error)
            if not self._stop_requested:
                self.failed.emit(str(error))
        finally:
            self._emit_completed()

    def _upload_one(self, service, match):
        self.product_started.emit(match)
        worker = self

        class Progress:
            def __call__(self, message):
                worker.progress_changed.emit(str(message))

            def stage_changed(self, stage, state, detail=''):
                worker.stage_changed.emit(match, stage, state, str(detail))

        return service.upload_and_save(match, self.output_root,
                                       options=self.options, progress=Progress())

    def _emit_completed(self):
        self.completed.emit()
