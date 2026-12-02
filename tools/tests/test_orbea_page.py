"""Orbea navigation must survive an absent optional paint-mapping asset."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QWidget

from GUI_Qt.orbea.colour_attributes import OrbeaColourAttributePanel
from GUI_Qt.screens.OrbeaScreen import OrbeaScreen
from tools.orbea_automation.colour_attributes import ColourAttributeEntry, ColourAttributeMapping


class OrbeaPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_main(self):
        main = QWidget()
        main.i18n = SimpleNamespace(tr=lambda key, **kwargs: key)
        main.settings = None
        main.driver = None
        self.addCleanup(main.deleteLater)
        return main

    def test_orbea_page_opens_with_missing_colour_mapping(self):
        with patch('GUI_Qt.orbea.colour_attributes.load_colour_mapping', side_effect=FileNotFoundError('missing paint catalogue')):
            screen = OrbeaScreen(self.make_main())
        self.assertEqual(screen.objectName(), 'OrbeaScreen')
        self.assertIn('missing paint catalogue', screen._model_copy_panel.colours.error)
        self.assertIsNone(screen._model_copy_panel.colours.mapping)
        self.assertFalse(screen._model_copy_panel.start.isEnabled())
        self.assertIsNotNone(screen._upload_panel)
        screen._switch_section('tools')
        screen._switch_section('automation')

    def test_corrupt_mapping_does_not_block_orbea_page(self):
        error = json.JSONDecodeError('invalid catalogue', '{', 0)
        with patch('GUI_Qt.orbea.colour_attributes.load_colour_mapping', side_effect=error):
            screen = OrbeaScreen(self.make_main())
        self.assertIn('invalid catalogue', screen._model_copy_panel.colours.error)

    def test_reload_recovers_panel_when_catalogue_becomes_available(self):
        screen = self.make_main()
        screen._setting_get = lambda key, default: default
        screen._setting_set = lambda *args: None
        translate = lambda key, fallback, **kwargs: fallback.format(**kwargs)
        with patch('GUI_Qt.orbea.colour_attributes.load_colour_mapping', side_effect=FileNotFoundError('missing')):
            panel = OrbeaColourAttributePanel(screen, translate)
        self.assertFalse(panel.table.isEnabled())
        mapping = ColourAttributeMapping([ColourAttributeEntry('black', 'Black', ('Juoda',))])
        with patch('GUI_Qt.orbea.colour_attributes.load_colour_mapping', return_value=mapping):
            panel._reload()
        self.assertEqual(panel.error, '')
        self.assertTrue(panel.table.isEnabled())
        self.assertEqual(panel.table.rowCount(), 1)
        self.assertEqual(panel.mapping.values_for('Black'), ('Juoda',))


if __name__ == '__main__':
    unittest.main()
