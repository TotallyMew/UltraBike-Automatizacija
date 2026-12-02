"""Local HugeRTE integration; no live PIMBO product or session is used.

Set PIMBO_TEST_CHROMEDRIVER and PIMBO_TEST_HUGERTE to an installed driver's path
and an extracted HugeRTE package folder. PIMBO_TEST_KROSS_ROOT optionally replays
the user's saved Esker source/live-DOM evidence through the real serializer.
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from Managers.PimboProductEditor import DESCRIPTION_EXPORT_JS, PimboProductEditor


class DescriptionExportReaderTests(unittest.TestCase):
    def make_editor(self, exports):
        driver = Mock()
        driver.execute_script.side_effect = exports
        editor = PimboProductEditor(driver, timeout=0.4)
        editor.open_section = Mock()
        editor._find_visible = Mock(return_value=object())
        return editor

    def test_reads_exported_html_without_switching_frames_or_reading_inner_html(self):
        editor = self.make_editor([{'html': '<p>Description</p>'}])
        self.assertEqual(editor.description_html(), '<p>Description</p>')
        editor.driver.switch_to.frame.assert_not_called()
        editor.driver.find_element.assert_not_called()
        self.assertEqual(editor.driver.execute_script.call_args.args[0], DESCRIPTION_EXPORT_JS)

    def test_ready_empty_description_is_valid_for_setters(self):
        self.assertEqual(self.make_editor([{'html': ''}]).description_html(), '')

    def test_required_content_waits_through_initial_empty_export(self):
        editor = self.make_editor([None, {'html': ''}, {'html': '<p>Loaded</p>'}])
        self.assertEqual(editor.description_html(require_content=True), '<p>Loaded</p>')

    def test_missing_export_api_does_not_fall_back_to_editing_dom(self):
        editor = self.make_editor([])
        editor.driver.execute_script.side_effect = None
        editor.driver.execute_script.return_value = None
        with self.assertRaisesRegex(TimeoutException, 'export API'):
            editor.description_html()
        editor.driver.find_element.assert_not_called()


@unittest.skipUnless(os.environ.get('PIMBO_TEST_CHROMEDRIVER') and os.environ.get('PIMBO_TEST_HUGERTE'),
                     'Set PIMBO_TEST_CHROMEDRIVER and PIMBO_TEST_HUGERTE for local HugeRTE tests')
class HugeRTEDescriptionExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.page = root / 'fixture.html'
        cls.page.write_text('''<!doctype html><html><body><main>
            <textarea id="description"></textarea><textarea id="other"></textarea>
            </main><script src="/hugerte/hugerte.min.js"></script><script>
            window.testReady = false;
            hugerte.init({selector:'textarea',plugins:'media code',toolbar:'code media',
                skin_url:'/hugerte/skins/ui/oxide',content_css:false,menubar:false,valid_elements:'*[*]',
                convert_urls:false,entity_encoding:'raw'}).then(() => window.testReady = true);
            </script></body></html>''', encoding='utf-8')
        package = Path(os.environ['PIMBO_TEST_HUGERTE']).resolve()

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                directory = root
                super().__init__(*args, directory=str(directory), **kwargs)

            def translate_path(self, path):
                if path.startswith('/hugerte/'):
                    relative = path[len('/hugerte/'):].split('?')[0]
                    target = (package / relative).resolve()
                    if target.is_relative_to(package):
                        return str(target)
                return super().translate_path(path)

            def log_message(self, *_args):
                pass

            def handle(self):
                try:
                    super().handle()
                except (ConnectionResetError, BrokenPipeError):
                    pass  # Chrome can cancel prefetch connections during cleanup.

        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        options = webdriver.ChromeOptions()
        options.add_argument('--headless=new')
        options.add_argument('--no-proxy-server')
        cls.driver = webdriver.Chrome(service=Service(os.environ['PIMBO_TEST_CHROMEDRIVER']), options=options)
        cls.driver.execute_cdp_cmd('Network.enable', {})
        cls.driver.execute_cdp_cmd('Network.setBlockedURLs', {'urls': ['https://*']})
        cls.url = f'http://127.0.0.1:{cls.server.server_port}/fixture.html'

    @classmethod
    def tearDownClass(cls):
        cls.driver.quit()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.temp.cleanup()

    def setUp(self):
        self.driver.get(self.url)
        WebDriverWait(self.driver, 10).until(lambda driver: driver.execute_script('return window.testReady === true'))
        self.editor = PimboProductEditor(self.driver)
        self.editor.open_section = Mock()
        self.editor.description_diagnostics_dir = Path(self.temp.name) / 'diffs'

    def test_real_source_dialog_paste_and_serialized_video_read(self):
        # KROSS embeds sit in a video container, rather than as inline elements
        # at the editor root (which HugeRTE must wrap in a paragraph).
        source = ('<p>Full description</p><div class="pagebuilder-video-container">'
                  '<iframe allowfullscreen="" data-element="video" frameborder="0" '
                  'src="https://www.youtube.com/embed/test-video"></iframe></div>')
        self.assertTrue(self.editor.set_description_html(source))
        exported = self.editor.description_html()
        self.assertNotIn('mce-preview-object', exported)
        self.assertIn('data-element="video"', exported)
        self.assertEqual(self.editor.normalize_description_html(source, editor_cleanup=True),
                         self.editor.normalize_description_html(exported, editor_cleanup=True))

    def test_visible_iframe_is_used_even_when_another_editor_is_active(self):
        self.driver.execute_script("hugerte.get('description').setContent('<p>Correct locale</p>');"
                                   "hugerte.get('other').setContent('<p>Wrong locale</p>');hugerte.get('other').focus();")
        self.assertEqual(self.editor.description_html(), '<p>Correct locale</p>')

    def test_missing_api_does_not_accept_raw_live_dom(self):
        self.driver.execute_script("hugerte.get('description').setContent('<p>Live DOM</p>');window.hugerte = undefined;")
        self.editor.timeout = 0.2
        with self.assertRaisesRegex(TimeoutException, 'export API'):
            self.editor.description_html()

    @unittest.skipUnless(os.environ.get('PIMBO_TEST_KROSS_ROOT'), 'Optional original Esker evidence')
    def test_actual_failed_esker_live_dom_exports_back_to_original_content(self):
        root = Path(os.environ['PIMBO_TEST_KROSS_ROOT'])
        for sku in ('KREK3Z28X22U011158', 'KREK5Z28X22U011164'):
            with self.subTest(sku=sku):
                saved = json.loads((root / sku / 'kross-upload-result.json').read_text(encoding='utf-8'))
                evidence = saved['preparation']['description_diff']
                source = Path(evidence['source_path']).read_text(encoding='utf-8')
                live_dom = Path(evidence['retained_path']).read_text(encoding='utf-8')
                self.driver.execute_script("hugerte.get('description').getBody().innerHTML = arguments[0];", live_dom)
                exported = self.editor.description_html()
                self.assertIn('mce-resizehandle', live_dom)
                self.assertNotIn('mce-resizehandle', exported)
                self.assertNotIn('mce-preview-object', exported)
                self.assertEqual(self.editor.normalize_description_html(source, editor_cleanup=True),
                                 self.editor.normalize_description_html(exported, editor_cleanup=True))


if __name__ == '__main__':
    unittest.main()
