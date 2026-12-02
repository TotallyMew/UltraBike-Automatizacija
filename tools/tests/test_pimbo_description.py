"""Description comparison failures retain readable and exact diagnostic evidence."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from selenium.common.exceptions import TimeoutException

from Managers.PimboProductEditor import PimAutomationError, PimPreparationResult, PimboProductEditor


class PimboDescriptionPasteTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def make_editor(self, source, *, truncated=False, retained=None):
        editor = PimboProductEditor(Mock())
        editor._bound_product_id = 'test-product'
        editor.description_diagnostics_dir = self.directory
        editor._assert_bound_product = Mock()
        editor.open_section = Mock()
        reads = []
        def read_description():
            reads.append(True)
            return '<p>Old description</p>' if len(reads) == 1 else retained
        editor.description_html = Mock(side_effect=read_description)
        source_button, dialog, field, save_button = (Mock() for _ in range(4))
        field.get_attribute.return_value = source[:5] if truncated else source
        field.is_displayed.return_value = True
        save_button.is_displayed.return_value = True
        dialog.find_elements.side_effect = lambda by, selector: (
            [field] if selector == 'textarea.tox-textarea' else [save_button]
        )
        state = {'open': False}

        def find_visible(by, selector):
            if selector == "main .tox button[aria-label='Source code']":
                return source_button
            return dialog if state['open'] else None

        def click(element):
            if element is source_button:
                state['open'] = True
            elif element is save_button:
                state['open'] = False

        def wait(predicate, message, timeout=None):
            result = predicate()
            if not result:
                raise TimeoutException(message)
            return result

        editor._find_visible = Mock(side_effect=find_visible)
        editor._click = Mock(side_effect=click)
        editor._wait_until = Mock(side_effect=wait)
        editor._set_input_value = Mock()
        return editor, field, save_button

    def test_editor_cleanup_fails_with_diff_and_original_html_evidence(self):
        source = '<div class="pagebuilder-column" data-content-type="column"><p>New description</p></div>'
        retained = '<div><p>New description</p></div>'
        editor, field, save_button = self.make_editor(source, retained=retained)
        with self.assertRaisesRegex(PimAutomationError, 'Visible text matches.*Removed attributes') as raised:
            editor.set_description_html(source)
        editor._set_input_value.assert_called_once_with(field, source)
        editor._click.assert_any_call(save_button)
        evidence = editor.description_diff
        self.assertIn(evidence['report_path'], str(raised.exception))
        self.assertEqual(Path(evidence['source_path']).read_text(encoding='utf-8'), source)
        self.assertEqual(Path(evidence['retained_path']).read_text(encoding='utf-8'), retained)
        diff = Path(evidence['diff_path']).read_text(encoding='utf-8')
        self.assertIn('-<div class=', diff)
        self.assertIn('+<div>', diff)
        self.assertTrue(Path(evidence['report_path']).is_file())

    def test_matching_normalized_html_proceeds_without_a_report(self):
        source = '<p>New description</p>'
        editor, _field, _save = self.make_editor(source, retained='<p data-mce-style="x">New description</p>')
        self.assertTrue(editor.set_description_html(source))
        self.assertEqual(editor.description_diff, {})
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_observed_kross_cleanup_preserves_content_and_passes(self):
        source = ('<picture><source alt="Disc Brakes" srcset="brakes.webp" type="image/webp"/>'
                  '<img alt="Disc Brakes" src="brakes.png"/></picture>'
                  '<div><strong>Disc Brakes</strong>\n<span>Full description\n'
                  'with all the original text.\n</span>\n</div>')
        retained = ('<picture><source srcset="brakes.webp" type="image/webp"/>'
                    '<img alt="Disc Brakes" src="brakes.png"/></picture>'
                    '<div><strong>Disc Brakes</strong>Full description with all the original text.</div>')
        editor, _field, _save = self.make_editor(source, retained=retained)
        self.assertTrue(editor.set_description_html(source))
        self.assertEqual(editor.description_diff, {})
        self.assertNotEqual(editor.normalize_description_html(source), editor.normalize_description_html(retained))

    def test_cleanup_does_not_hide_missing_text_images_links_or_formatting(self):
        source = ('<div><strong>Disc Brakes</strong><span>Full description</span>'
                  '<a href="https://example.com/product">Details</a>'
                  '<picture><source alt="Photo" srcset="photo.webp"/>'
                  '<img alt="Photo" src="photo.png"/></picture></div>')
        for retained in (
            source.replace('Full description', 'Full'),
            source.replace('<strong>Disc Brakes</strong>', 'Disc Brakes'),
            source.replace('<img alt="Photo" src="photo.png"/>', ''),
            source.replace('src="photo.png"', 'src="different.png"'),
            source.replace('srcset="photo.webp"', 'srcset="different.webp"'),
            source.replace('alt="Photo" src="photo.png"', 'alt="Changed" src="photo.png"'),
            source.replace('https://example.com/product', 'https://example.com/other'),
        ):
            with self.subTest(retained=retained):
                editor, _field, _save = self.make_editor(source, retained=retained)
                with self.assertRaises(PimAutomationError):
                    editor.set_description_html(source)
                self.assertTrue(Path(editor.description_diff['report_path']).is_file())

    def test_styled_and_classed_spans_remain_significant(self):
        for attributes in ('style="color:red"', 'class="important"', 'id="detail"'):
            source = f'<p><span {attributes}>Full description</span></p>'
            editor, _field, _save = self.make_editor(source, retained='<p>Full description</p>')
            with self.subTest(attributes=attributes), self.assertRaises(PimAutomationError):
                editor.set_description_html(source)

    def test_preformatted_and_nonbreaking_whitespace_remain_significant(self):
        for source, retained in (
            ('<pre>A\n  B</pre>', '<pre>A B</pre>'),
            ('<pre> \n </pre>', '<pre></pre>'),
            ('<code>A\n  B</code>', '<code>A B</code>'),
            ('<p style="white-space: pre-wrap">A\n  B</p>', '<p style="white-space: pre-wrap">A B</p>'),
            ('<p>A\u00a0B</p>', '<p>A B</p>'),
            ('<p>A <span>B</span></p>', '<p>AB</p>'),
        ):
            with self.subTest(source=source):
                self.assertNotEqual(
                    PimboProductEditor.normalize_description_html(source, editor_cleanup=True),
                    PimboProductEditor.normalize_description_html(retained, editor_cleanup=True))

    def test_normal_html_whitespace_cleanup_is_accepted(self):
        source = '<p> Full\n   description </p>'
        editor, _field, _save = self.make_editor(source, retained='<p>Full description</p>')
        self.assertTrue(editor.set_description_html(source))

    def test_empty_div_editor_filler_is_accepted_but_content_spaces_still_matter(self):
        source = '<div data-content-type="html"></div><div class="value"></div>'
        retained = source.replace('</div>', '&nbsp;</div>')
        editor, _field, _save = self.make_editor(source, retained=retained)
        self.assertTrue(editor.set_description_html(source))
        for source, retained in (
            ('<div>A&nbsp;B</div>', '<div>A B</div>'),
            ('<div><span class="space">&nbsp;</span></div>', '<div><span class="space"></span></div>'),
            ('<div style="white-space:pre">&nbsp;</div>', '<div style="white-space:pre"></div>'),
            ('<div>&nbsp;&nbsp;</div>', '<div></div>'),
        ):
            with self.subTest(source=source):
                self.assertNotEqual(
                    editor.normalize_description_html(source, editor_cleanup=True),
                    editor.normalize_description_html(retained, editor_cleanup=True))

    def test_media_boolean_serialization_does_not_hide_changed_or_missing_video(self):
        source = '<div><iframe allowfullscreen="" src="https://www.youtube.com/embed/video"></iframe></div>'
        equivalent = source.replace('allowfullscreen=""', 'allowfullscreen="allowfullscreen"')
        editor, _field, _save = self.make_editor(source, retained=equivalent)
        self.assertTrue(editor.set_description_html(source))
        for changed in (source.replace('allowfullscreen="" ', ''),
                        source.replace('/embed/video', '/embed/other'),
                        '<div></div>'):
            with self.subTest(retained=changed):
                editor, _field, _save = self.make_editor(source, retained=changed)
                with self.assertRaises(PimAutomationError):
                    editor.set_description_html(source)

    def test_lost_text_is_identified_and_report_markup_is_escaped(self):
        source = '<p>New description</p><script>alert(1)</script>'
        editor, _field, _save = self.make_editor(source, retained='<p>New</p>')
        with self.assertRaisesRegex(PimAutomationError, 'Visible text differs'):
            editor.set_description_html(source)
        report = Path(editor.description_diff['report_path']).read_text(encoding='utf-8')
        self.assertNotIn('<script>', report)
        self.assertIn('&lt;script&gt;', report)

    def test_diagnostic_metadata_survives_result_serialization(self):
        result = PimPreparationResult('SKU', description_diff={'report_path': 'test.html', 'summary': 'Test'})
        self.assertEqual(PimPreparationResult.from_dict(result.to_dict()), result)
        self.assertEqual(PimPreparationResult.from_dict({'product_code': 'SKU'}).description_diff, {})

    def test_incomplete_textarea_input_is_still_rejected_before_apply(self):
        source = '<p>New description</p>'
        editor, _field, save_button = self.make_editor(source, truncated=True)
        with self.assertRaisesRegex(PimAutomationError, 'Source Code textarea input'):
            editor.set_description_html(source)
        self.assertNotIn(unittest.mock.call(save_button), editor._click.call_args_list)


if __name__ == '__main__':
    unittest.main()
