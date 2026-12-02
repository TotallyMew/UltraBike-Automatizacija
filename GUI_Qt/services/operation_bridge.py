"""Qt signal bridge and QThread lifecycle adapter for ``OperationTracker``."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Signal

from Managers.OperationTracker import (
    OperationKind,
    OperationRecord,
    OperationStatus,
    OperationTracker,
    TERMINAL_STATUSES,
)


def track_qthread(
    tracker: OperationTracker,
    worker: Any,
    kind: OperationKind | str,
    source_route: str,
    **metadata: Any,
) -> OperationRecord:
    """Track a retained QThread using its common lifecycle/progress signals."""
    if not metadata.get("batch_id"):
        uploader = getattr(worker, "uploader", None)
        metadata["batch_id"] = str(
            getattr(worker, "batch_id", "")
            or getattr(worker, "_batch_id", "")
            or getattr(uploader, "batch_id", "")
            or ""
        )

    def cancel_worker() -> None:
        for method_name in ("request_stop", "stop", "cancel"):
            method = getattr(worker, method_name, None)
            if callable(method):
                method()
                return
        worker.requestInterruption()

    record = tracker.create(kind, source_route, cancel=cancel_worker, **metadata)
    operation_id = record.id
    started_signal = getattr(worker, "started", None)
    if hasattr(started_signal, "connect"):
        started_signal.connect(lambda: tracker.start(operation_id))

    def on_progress(*args: Any) -> None:
        numbers = [value for value in args if isinstance(value, int) and not isinstance(value, bool)]
        text = next((value for value in args if isinstance(value, str)), None)
        latest = tracker.get(operation_id) or record
        payload = args[0] if len(args) == 1 else None
        if payload is not None and not numbers and not isinstance(payload, (str, bytes)):
            getter = (
                payload.get
                if isinstance(payload, dict)
                else lambda key, default=None: getattr(payload, key, default)
            )
            current_value = getter("current", getter("done", latest.current))
            total_value = getter("total", latest.total)
            if isinstance(current_value, int):
                numbers.append(current_value)
            if isinstance(total_value, int):
                numbers.append(total_value)
            text = getter("message", getter("detail", text))
            stage = getter("stage", getter("phase", None))
        else:
            stage = None
        current = numbers[0] if numbers else latest.current
        total = numbers[1] if len(numbers) > 1 else latest.total
        tracker.progress(operation_id, current, total, stage=stage, message=text)

    for signal_name in ("progress", "progress_update", "progress_changed", "progressChanged"):
        signal = getattr(worker, signal_name, None)
        if hasattr(signal, "connect"):
            try:
                signal.connect(on_progress)
            except (TypeError, RuntimeError):
                pass

    def on_error(*args: Any) -> None:
        error = next((str(value) for value in args if value), "Operation failed")
        tracker.finish(operation_id, OperationStatus.FAILED, error_summary=error)

    for signal_name in ("error", "failed"):
        signal = getattr(worker, signal_name, None)
        if hasattr(signal, "connect"):
            try:
                signal.connect(on_error)
            except (TypeError, RuntimeError):
                pass

    def on_result(*args: Any) -> None:
        latest = tracker.get(operation_id)
        if latest is None or latest.status in TERMINAL_STATUSES:
            return
        payload = args[0] if len(args) == 1 else None
        payload_status = ""
        payload_error = ""
        payload_output = ""
        if payload is not None and not isinstance(payload, (str, bytes, bool, int)):
            getter = (
                payload.get
                if isinstance(payload, dict)
                else lambda key, default=None: getattr(payload, key, default)
            )
            raw_status = getter("status", "")
            payload_status = str(getattr(raw_status, "value", raw_status) or "").lower()
            payload_error = str(getter("error", getter("error_summary", "")) or "")
            payload_output = str(
                getter("output_path", getter("run_dir", getter("workbook_path", ""))) or ""
            )
        if args and isinstance(args[0], bool) and not args[0]:
            terminal = OperationStatus.FAILED
        elif any(word in payload_status for word in ("fail", "error")):
            terminal = OperationStatus.FAILED
        elif any(word in payload_status for word in ("cancel", "discard", "stop")):
            terminal = OperationStatus.CANCELLED
        elif "partial" in payload_status or "incomplete" in payload_status:
            terminal = OperationStatus.PARTIAL
        elif latest.kind == OperationKind.BATCH_VARIANTS and len(args) >= 2:
            succeeded, total = int(args[0]), int(args[1])
            terminal = (
                OperationStatus.SUCCEEDED
                if total == 0 or succeeded >= total
                else OperationStatus.PARTIAL
                if succeeded > 0
                else OperationStatus.FAILED
            )
        elif latest.kind == OperationKind.SPEC_SCANNER and len(args) >= 3:
            handled, errors = int(args[0]) + int(args[1]), int(args[2])
            terminal = (
                OperationStatus.SUCCEEDED
                if errors == 0
                else OperationStatus.PARTIAL
                if handled > 0
                else OperationStatus.FAILED
            )
        elif len(args) >= 2 and all(
            isinstance(value, int) and not isinstance(value, bool) for value in args[:2]
        ):
            succeeded, errors = int(args[0]), int(args[1])
            terminal = (
                OperationStatus.SUCCEEDED
                if errors == 0
                else OperationStatus.PARTIAL
                if succeeded > 0
                else OperationStatus.FAILED
            )
        else:
            terminal = OperationStatus.SUCCEEDED
        text = next((value for value in args if isinstance(value, str)), None)
        tracker.finish(
            operation_id,
            terminal,
            message=text if terminal != OperationStatus.FAILED else None,
            error_summary=(payload_error or text) if terminal == OperationStatus.FAILED else None,
            output_path=payload_output or None,
        )

    for signal_name in ("completed", "done", "succeeded"):
        signal = getattr(worker, signal_name, None)
        if hasattr(signal, "connect"):
            try:
                signal.connect(on_result)
            except (TypeError, RuntimeError):
                pass

    cancelled_signal = getattr(worker, "cancelled", None)
    if hasattr(cancelled_signal, "connect"):
        try:
            cancelled_signal.connect(
                lambda *args: tracker.finish(operation_id, OperationStatus.CANCELLED)
            )
        except (TypeError, RuntimeError):
            pass

    def on_finished(*args: Any) -> None:
        latest = tracker.get(operation_id)
        if latest is None or latest.status in TERMINAL_STATUSES:
            return
        if latest.status == OperationStatus.STOPPING:
            terminal = OperationStatus.CANCELLED
        elif args and isinstance(args[0], bool) and not args[0]:
            terminal = OperationStatus.FAILED
        else:
            terminal = OperationStatus.SUCCEEDED
        text = next((value for value in args if isinstance(value, str)), None)
        tracker.finish(
            operation_id,
            terminal,
            message=text if terminal == OperationStatus.SUCCEEDED else None,
            error_summary=text if terminal == OperationStatus.FAILED else None,
        )

    finished_signal = getattr(worker, "finished", None)
    if hasattr(finished_signal, "connect"):
        try:
            finished_signal.connect(on_finished)
        except (TypeError, RuntimeError):
            pass
    return record


class OperationTrackerBridge(QObject):
    """Relay pure-Python ``OperationTracker`` notifications as Qt signals."""

    operationChanged = Signal(str)
    runningCountChanged = Signal(int)

    def __init__(self, tracker: OperationTracker, parent: QObject | None = None):
        super().__init__(parent)
        self.tracker = tracker
        self._listener = self._on_tracker_changed
        self.tracker.add_listener(self._listener)
        self.destroyed.connect(self._detach)

    def _detach(self, *_args: Any) -> None:
        self.tracker.remove_listener(self._listener)

    def _on_tracker_changed(self, operation_id: str, running_count: int) -> None:
        try:
            self.operationChanged.emit(operation_id)
            self.runningCountChanged.emit(running_count)
        except RuntimeError:
            self.tracker.remove_listener(self._listener)

    def track_qthread(
        self,
        worker: Any,
        kind: OperationKind | str,
        source_route: str,
        **metadata: Any,
    ) -> OperationRecord:
        return track_qthread(self.tracker, worker, kind, source_route, **metadata)
