"""Regression coverage for the five-field KROSS pre-fill boundary."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from Managers.PimboProductEditor import (
    PimAiStepResult, PimPreparationResult, PimPreparationStatus, PimboProductEditor,
)
from tools.kross_automation import (
    KrossAutomationService, KrossMatch, KrossProductData, KrossWorkflowOptions,
    build_kross_specification_plan,
)


NAME = 'KROSS Alta 2.0 MY26 / Black/Pink Matte / plento dviratis (28")'
SOURCE = "\n".join((
    'MATERIAŁ RAMY: ALUMINIUM',
    'TARCZA HAMULCOWA PRZÓD: SHIMANO RT30 160',
    'TARCZA HAMULCOWA TYŁ: SHIMANO RT30 140',
    'WAGA: 10.5',
    'PEDAŁY: BRAK',
    'ROZMIAR KOŁA: 29"',
    'WYKOŃCZENIE LAKIERU: POŁYSK',
))
EXPECTED = {
    'Modelis': 'KROSS Alta 2.0',
    'Spalva': 'Black/Pink',
    'Lako užbaigimas': 'Matte',
    'Ratų dydis': '28"',
    'Galimi rėmo dydžiai': 'XS, S, M',
}


class KrossSpecificationPlanTests(unittest.TestCase):
    def test_component_source_cannot_add_or_override_prefill_fields(self):
        plan = build_kross_specification_plan(NAME, ('M', 'S', 'XS', 'M'), SOURCE)
        self.assertEqual(dict(plan.values), EXPECTED)

    def test_different_front_and_rear_rotors_remain_separate_ai_source_rows(self):
        plan = build_kross_specification_plan(NAME, ('M',), SOURCE)
        self.assertIn('TARCZA HAMULCOWA PRZÓD: SHIMANO RT30 160', plan.magic_ai_source)
        self.assertIn('TARCZA HAMULCOWA TYŁ: SHIMANO RT30 140', plan.magic_ai_source)
        self.assertIn('MATERIAŁ RAMY: ALUMINIUM', plan.magic_ai_source)
        self.assertNotIn('PEDAŁY', plan.magic_ai_source)
        self.assertNotIn('Pedalai', dict(plan.values))

    def test_prefill_works_without_component_source(self):
        plan = build_kross_specification_plan(NAME, ('S', 'XS', 'M'), '')
        self.assertEqual(dict(plan.values), EXPECTED)
        self.assertEqual(plan.magic_ai_source, '')

    def test_double_apostrophe_wheel_sizes_in_pimbo_names(self):
        for wheel in ('28', '27.5'):
            name = NAME.replace('(28\")', f"({wheel}'')")
            with self.subTest(name=name):
                plan = build_kross_specification_plan(name, ('M',), '')
                self.assertEqual(dict(plan.values)['Ratų dydis'], f'{wheel}\"')

    def test_missing_variant_sizes_do_not_clear_existing_frame_sizes(self):
        plan = build_kross_specification_plan(NAME, (), SOURCE)
        self.assertNotIn('Galimi rėmo dydžiai', dict(plan.values))
        self.assertEqual(len(plan.values), 4)

    def test_component_values_are_still_translated_for_magic_ai(self):
        plan = build_kross_specification_plan(NAME, ('M',), 'MATERIAŁ RAMY: STAL')
        self.assertEqual(plan.magic_ai_source, 'MATERIAŁ RAMY: STEEL')
        self.assertNotIn('Rėmo medžiaga', dict(plan.values))


class KrossLocalPackageTests(unittest.TestCase):
    def test_run_reports_are_not_loaded_as_a_product(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'UPLOAD-REPORTS').mkdir()
            (root / 'KREK1F28X17M010481').mkdir()
            discovery = KrossAutomationService.load_local_packages(root)
            self.assertEqual([match.sku for match in discovery.matches],
                             ['KREK1F28X17M010481'])


class KrossPrefillWorkflowTests(unittest.TestCase):
    def run_prefill(self, *, save, ai):
        # Exercise the actual service/shared workflow with a mocked editor.
        # Existing component data represents values filled by a previous AI run.
        existing = {
            'Rėmo medžiaga': 'Existing AI material',
            'Maksimalus stabdžių disko dydis': 'Existing AI disc value',
            'Pedalai': 'Existing AI pedals',
            'Svoris': '11.2',
            'Dviračio svoris (kg)': '',
        }
        values = dict(existing)
        editor = Mock(spec=PimboProductEditor)
        base = PimPreparationResult('SKU', 'product-1', status=PimPreparationStatus.NO_CHANGES)
        editor.begin.return_value = base
        editor.collect_variant_sizes.return_value = ['M', 'S', 'XS']
        editor.product_family.return_value = 'Dviračiai'

        def set_values(items, *, overwrite, move_if_empty):
            self.assertTrue(overwrite)
            self.assertEqual(move_if_empty, ())
            values.update(items)
            return {key: True for key, _ in items}

        def finish(result, *, changed_fields, ai_steps, warnings):
            return replace(result, status=(PimPreparationStatus.READY_FOR_REVIEW
                           if changed_fields else PimPreparationStatus.NO_CHANGES),
                           changed_fields=tuple(changed_fields), warnings=tuple(warnings))

        editor.set_specifications.side_effect = set_values
        editor.finish.side_effect = finish
        editor.save_and_verify.side_effect = lambda result: replace(
            result, status=PimPreparationStatus.SAVED_AUTOMATICALLY)
        editor.fill_empty_specifications_with_ai.return_value = PimAiStepResult(
            'specifications', success=True)
        service = KrossAutomationService.__new__(KrossAutomationService)
        url = 'https://pim.bo.ultrabike.lt/dashboard/products/product-1'
        service.pimbo_driver = SimpleNamespace(current_url=url)
        service.editor_factory = Mock(return_value=editor)
        service.translation_handler = None
        service.public_catalog = Mock()
        service.public_catalog.fetch_product.return_value = KrossProductData(
            'https://kross.pl/alta', NAME, '', SOURCE, ())
        match = KrossMatch('SKU', 'found', pimbo_product_id='product-1',
                           pimbo_product_name=NAME, pimbo_product_url=url,
                           kross_url='https://kross.pl/alta')
        stages = ['specifications_prefill']
        if save:
            stages.append('save')
        if ai:
            stages.append('specifications_magic_ai')
        with patch('tools.supplier_upload.time.sleep'):
            result = service.upload_and_save(match, options=KrossWorkflowOptions.only(*stages))
        self.assertTrue(result.succeeded, result.preparation.error)
        self.assertIn('specifications_prefill', result.completed_stages)
        editor.set_specifications.assert_called_once()
        self.assertEqual(dict(editor.set_specifications.call_args.args[0]), EXPECTED)
        self.assertEqual({key: values[key] for key in existing}, existing)
        if ai:
            source = editor.fill_empty_specifications_with_ai.call_args.args[0]
            self.assertIn('SHIMANO RT30 160', source)
            self.assertIn('SHIMANO RT30 140', source)
        else:
            editor.fill_empty_specifications_with_ai.assert_not_called()
            service.public_catalog.fetch_product.assert_not_called()

    def test_prefill_only_preserves_existing_components_with_and_without_save(self):
        for save in (False, True):
            with self.subTest(save=save):
                self.run_prefill(save=save, ai=False)

    def test_prefill_plus_ai_preserves_existing_components_with_and_without_save(self):
        for save in (False, True):
            with self.subTest(save=save):
                self.run_prefill(save=save, ai=True)


if __name__ == '__main__':
    unittest.main()
