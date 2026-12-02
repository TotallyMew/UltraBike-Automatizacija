from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QTableWidget

from GUI_Qt.i18n import TRANSLATIONS, validate_translation_catalogs
from GUI_Qt.routes import ROUTES
from GUI_Qt.screens.BasePimboLookupScreen import DropZoneWidget
from GUI_Qt.screens.LoginScreen import LoginScreen
from GUI_Qt.styles.theme_config import get_accent_colors, get_section_tab_style
from GUI_Qt.widgets.EmptyStateWidget import EmptyStateWidget, TableEmptyStack, bind_debounced_search
from GUI_Qt.widgets.TopBar import TopBar


def _app():
    return QApplication.instance() or QApplication([])


class UiUxImprovementsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def test_topbar_browser_status_and_ambient_timer_pills(self):
        clicked = []
        bar = TopBar(
            "demo",
            on_reconnect=lambda: clicked.append("reconnect"),
            on_logout=lambda: clicked.append("logout"),
            on_timer=lambda: clicked.append("timer"),
        )
        bar.update_browser_status("connected")
        self.assertEqual(bar.browser_state, "connected")
        self.assertIn("●", bar.browser_button.text())

        bar.update_browser_status("busy")
        self.assertEqual(bar.browser_state, "busy")

        bar.update_running_jobs(2)
        self.assertFalse(bar.activity_button.isHidden())
        self.assertIn("2", bar.activity_button.text())

        bar.update_timer_status("running", "00:12:34")
        self.assertFalse(bar.timer_pill.isHidden())
        self.assertEqual(bar.timer_pill.text(), "00:12:34")
        bar.timer_pill.click()
        self.assertIn("timer", clicked)

        bar.update_timer_status(None, "")
        self.assertTrue(bar.timer_pill.isHidden())

    def test_compact_rail_operation_and_insight_icons_are_distinct(self):
        ops_icons = [r.icon for r in ROUTES if r.group == "operations"]
        self.assertEqual(len(ops_icons), len(set(ops_icons)), "Operations routes must have distinct icons")
        insights_icons = [r.icon for r in ROUTES if r.group == "insights"]
        self.assertEqual(len(insights_icons), len(set(insights_icons)), "Insights routes must have distinct icons")

    def test_table_empty_stack_and_debounced_search(self):
        table = QTableWidget(0, 2)
        cleared = []
        stack = TableEmptyStack(
            table,
            "No items",
            "Add one",
            action_text="Clear filters",
            on_action=lambda: cleared.append(True),
        )
        self.assertIs(stack.currentWidget(), stack.empty_state)
        stack.empty_state.action_button.click()
        self.assertEqual(cleared, [True])

        stack.set_empty(False)
        self.assertIs(stack.currentWidget(), table)

        line = QLineEdit()
        fired = []
        timer = bind_debounced_search(line, lambda: fired.append(line.text()), delay_ms=50)
        self.assertTrue(line.isClearButtonEnabled())
        line.setText("abc")
        self.assertTrue(timer.isActive())

    def test_drop_zone_keyboard_activation(self):
        dz = DropZoneWidget(lambda k, **kw: k)
        self.assertEqual(dz.focusPolicy(), Qt.FocusPolicy.StrongFocus)
        received = []
        dz.file_dropped.connect(received.append)
        event = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
        dz.keyPressEvent(event)
        self.assertEqual(received, ["__browse__"])

    def test_login_screen_enter_moves_focus_and_submits(self):
        fake_main = SimpleNamespace(
            i18n=SimpleNamespace(tr=lambda k, **kw: k),
            settings=SimpleNamespace(get_browser_choice=lambda: "Chrome"),
            credential_manager=SimpleNamespace(get_last_saved_email=lambda: ""),
            logger=mock.MagicMock(),
        )
        screen = LoginScreen(fake_main)
        submitted = []
        screen._on_login_clicked = lambda: submitted.append(True)
        screen.email_field.setText("user@ultrabike.lt")
        screen.password_field.setText("secret123")
        screen.password_field.returnPressed.emit()
        self.assertEqual(submitted, [True])

    def test_dark_accent_and_section_tab_style_and_i18n_parity(self):
        validate_translation_catalogs(TRANSLATIONS)
        dark_accent = get_accent_colors(True)["base"]
        self.assertNotEqual(dark_accent.upper(), "#2B2D42")
        self.assertIn("QTabBar::tab:selected", get_section_tab_style(True))
        self.assertIn("QTabBar::tab:selected", get_section_tab_style(False))


if __name__ == "__main__":
    unittest.main()
