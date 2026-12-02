import logging
from logging.handlers import RotatingFileHandler
import os
import threading
import traceback
from datetime import datetime
from pathlib import Path


class Logger:
    """Thread-safe rotating session logger backed by a buffered file handler."""

    MAX_BYTES = 5 * 1024 * 1024  # 5 MiB per log file
    BACKUP_COUNT = 5

    def __init__(self, log_dir=None):
        if log_dir is None:
            from Utilities.AppPaths import get_default_logs_dir
            log_dir = str(get_default_logs_dir())

        self.log_dir = str(Path(log_dir))
        os.makedirs(self.log_dir, exist_ok=True)
        self._lock = threading.Lock()

        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.log_file = os.path.join(self.log_dir, f"ultrabike_{timestamp}.log")
        self._handler = RotatingFileHandler(
            self.log_file,
            maxBytes=self.MAX_BYTES,
            backupCount=self.BACKUP_COUNT,
            encoding="utf-8",
            delay=False,
        )
        self._handler.setFormatter(logging.Formatter("%(message)s"))
        self._py_logger = logging.getLogger(f"ultrabike.session.{id(self)}")
        self._py_logger.setLevel(logging.INFO)
        self._py_logger.propagate = False
        self._py_logger.addHandler(self._handler)

        self._write_separator()
        self._write(f"SESSION START: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        self._write_separator()

    def _write_separator(self):
        self._write("=" * 80)

    def _write(self, message: str):
        with self._lock:
            if self._handler is None:
                return
            self._py_logger.info(message)

    def _format_timestamp(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    def log(self, module, message, **context):
        """General log entry with optional context."""
        timestamp = self._format_timestamp()
        log_entry = f"[{timestamp}] [{module}] {message}"
        if context:
            log_entry += "\n    Context: " + ", ".join(f"{k}={v!r}" for k, v in context.items())
        self._write(log_entry)

    def error(self, module, message, exception=None, **context):
        """Log error with exception details."""
        timestamp = self._format_timestamp()
        log_entry = f"[{timestamp}] [ERROR] [{module}] {message}"
        if exception:
            log_entry += f"\n    Exception: {type(exception).__name__}: {str(exception)}"
            try:
                tb = "".join(traceback.format_exception(type(exception), exception, exception.__traceback__))
                log_entry += "\n    Traceback:\n" + tb.rstrip("\n")
            except Exception:
                pass
        if context:
            log_entry += "\n    Context: " + ", ".join(f"{k}={v!r}" for k, v in context.items())
        self._write(log_entry)

    def start_operation(self, operation_name, **context):
        """Log the start of an operation."""
        self.log("OPERATION", f"START: {operation_name}", **context)

    def end_operation(self, operation_name, success=True, **context):
        """Log the end of an operation."""
        status = "SUCCESS" if success else "FAILED"
        self.log("OPERATION", f"END ({status}): {operation_name}", **context)

    def session_end(self):
        """Mark end of session and close the log handler."""
        self._write_separator()
        self._write(f"SESSION END: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        self._write_separator()
        self.close()

    def close(self):
        with self._lock:
            if self._handler is not None:
                try:
                    self._py_logger.removeHandler(self._handler)
                    self._handler.close()
                except Exception:
                    pass
                self._handler = None
