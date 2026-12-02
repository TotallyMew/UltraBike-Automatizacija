"""KROSS run presentation; no collection or upload execution belongs here."""
from datetime import datetime
from uuid import uuid4

from tools.pimbo_automation.checkpoint import SupplierRunReport


STAGE_LABELS = {
    'product_photos': 'Upload product photos',
    'size_tables': 'Upload SIZE/HEIGHT crop',
    'geometry': 'Upload full geometry table',
    'description_source': 'Paste KROSS description',
    'description_magic_ai': 'MagicAI description',
    'product_family': 'Set family: Dviračiai',
    'brand': 'Set brand: KROSS',
    'category_magic_ai': 'MagicAI category',
    'translations': 'Translate LT → EN / LV / EE',
    'save': 'Save Draft product',
    'specifications_prefill': 'Fill model, colour, finish, wheel and frame sizes',
    'specifications_magic_ai': 'MagicAI specifications',
}


class KrossRunReport(SupplierRunReport):
    stage_labels = STAGE_LABELS
    report_prefix = "kross"

    def __init__(self, matches, options, root=None, *, kind='upload', browser_count=1):
        super().__init__(matches, options, root, browser_count=browser_count)
        if self.root:
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:8]
            self.log_path = self.root / 'upload-reports' / f'kross-{kind}-{stamp}.log'
            self.snapshot_path = self.log_path.with_suffix('.json')

    def outcome(self):
        title, reason = super().outcome()
        if title == 'Run finished with failures':
            reason = 'All products were attempted. Review the grouped causes before rerunning failed products.'
        return title, reason
