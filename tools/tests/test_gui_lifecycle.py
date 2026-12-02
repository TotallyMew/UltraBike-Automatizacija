from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from GUI_Qt.screens.BassoImageScreen import BassoImageWorker
from GUI_Qt.screens.PinarelloImageScreen import PinarelloImageWorker, PinarelloPreviewWorker
from GUI_Qt.services.navigation import NavigationService
from GUI_Qt.services.product_work import product_work_is_active
from GUI_Qt.services.updates import UpdateService


def _app():
    return QApplication.instance() or QApplication([])


class GuiLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def test_image_workers_do_not_shadow_qthread_finished_signal(self):
        for worker_cls in (BassoImageWorker, PinarelloPreviewWorker, PinarelloImageWorker):
            # Native QThread.finished must NOT be overridden by a custom Signal in subclass dict
            self.assertNotIn("finished", worker_cls.__dict__)
            self.assertIn("completed", worker_cls.__dict__)
            self.assertTrue(callable(getattr(worker_cls, "request_stop", None)))

    def test_confirm_unsaved_edits_allows_close_even_when_worker_is_running(self):
        fake_worker = mock.MagicMock(spec=QThread)
        fake_worker.isRunning.return_value = True

        fake_screen = SimpleNamespace(worker=fake_worker, has_unsaved_changes=False)
        fake_stack = SimpleNamespace(currentWidget=lambda: fake_screen)
        fake_main = SimpleNamespace(
            content_stack=fake_stack,
            browser_lease_owner=lambda: fake_screen,
            i18n=SimpleNamespace(tr=lambda k, **kw: k),
            logger=mock.MagicMock(),
        )
        nav = NavigationService(fake_main)
        # Normal navigation is blocked while worker runs, but logout/close unsaved-edit check passes
        self.assertTrue(nav.confirm_unsaved_edits())

    def test_update_service_restores_ui_on_download_failure(self):
        hide_called = []
        errors = []
        fake_main = SimpleNamespace(
            _hide_loading=lambda: hide_called.append(True),
            _show_loading=lambda _msg: None,
            i18n=SimpleNamespace(tr=lambda k, **kw: k),
            settings=SimpleNamespace(get=lambda _k, d=None: d),
            _update_worker=None,
        )
        svc = UpdateService(fake_main)
        svc._show_error = lambda msg: errors.append(msg)
        svc._downloaded(False, "", "Network error")
        self.assertEqual(hide_called, [True])
        self.assertEqual(errors, ["Network error"])

    def test_product_work_is_active_handles_dead_selenium_driver(self):
        class DeadDriver:
            @property
            def current_url(self):
                raise RuntimeError("invalid session id")

        fake_main = SimpleNamespace(driver=DeadDriver())
        self.assertFalse(product_work_is_active(fake_main))


if __name__ == "__main__":
    unittest.main()
