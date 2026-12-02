"""Local browser regressions; set PIMBO_TEST_CHROMEDRIVER to run offline."""

import os
from pathlib import Path
import unittest
from urllib.parse import quote

from selenium import webdriver
from selenium.common.exceptions import JavascriptException
from selenium.webdriver.chrome.service import Service

from tools.orbea_automation.models import PimboFilterSpec
from tools.orbea_automation.pimbo import PimboBrowserClient


@unittest.skipUnless(os.environ.get("PIMBO_TEST_CHROMEDRIVER"), "Set PIMBO_TEST_CHROMEDRIVER")
class PimboListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        options.add_argument("--no-proxy-server")
        cls.driver = webdriver.Chrome(
            service=Service(os.environ["PIMBO_TEST_CHROMEDRIVER"]), options=options
        )

    @classmethod
    def tearDownClass(cls):
        cls.driver.quit()

    def setUp(self):
        self.client = PimboBrowserClient(
            self.driver, search_term="kross", expected_brand="kross", run_name="KROSS"
        )
        self.spec = PimboFilterSpec()

    def load_table(self, headers=None, **overrides):
        # Separate selection/image cells, hidden Type/Variants, and '+N' SKU
        # decorations reproduce the supplied PIMBO HTML.
        headers = headers or ["Select", "Image", "Product", "Brand", "Qty", "Status", "Complete", "Updated"]
        values = {
            "Select": '<span role="checkbox"></span>',
            "Image": '<svg></svg>',
            "Product": '<span class="font-medium" title="KROSS Trans T500 MY27">KROSS Trans T500 MY27</span>'
                       '<span class="font-mono">KRTR5T28X17W011036 +1</span>',
            "Brand": "KROSS", "Qty": "19", "Status": "Draft",
            "Type": "Bicycle", "Variants": "2",
            "Complete": '<span class="font-mono">70</span>', "Updated": "11/26/2026",
        }
        values.update(overrides)
        head = "".join(f"<th>{'' if h in ('Select', 'Image') else h}</th>" for h in headers)
        body = "".join(f"<td>{values[h]}</td>" for h in headers)
        self.load_html(f'<table><thead><tr>{head}</tr></thead><tbody>'
                       f'<tr data-slot="table-row">{body}</tr></tbody></table>')

    def load_html(self, html):
        self.driver.get("data:text/html;charset=utf-8," + quote(f"<main>{html}</main>"))

    def test_separate_image_and_hidden_optional_columns(self):
        self.load_table()
        snapshots = self.client._page_list_snapshots()
        self.client._verify_list_snapshots(snapshots, self.spec)
        self.assertEqual(snapshots[0]["brand"], "KROSS")
        self.assertEqual(snapshots[0]["list_stock"], 19)
        self.assertEqual(snapshots[0]["list_status"], "Draft")
        self.assertEqual(snapshots[0]["visible_code"], "KRTR5T28X17W011036")
        self.assertIsNone(snapshots[0]["variant_count"])
        self.assertEqual(self.client._row_snapshot(0)[1], snapshots[0])

    def test_reordered_columns_with_type_and_variants(self):
        self.load_table(["Select", "Status", "Variants", "Image", "Brand", "Product", "Qty", "Type"])
        snapshot = self.client._row_snapshot(0)[1]
        self.client._verify_list_snapshots([snapshot], self.spec)
        self.assertEqual(snapshot["variant_count"], 2)
        self.assertEqual(snapshot["list_stock"], 19)
        self.assertEqual(snapshot["visible_code"], "KRTR5T28X17W011036")

    def test_missing_brand_with_supplier_title_is_collectable(self):
        self.load_table(Brand="")
        self.client._verify_list_snapshots(self.client._page_list_snapshots(), self.spec)

    def test_explicit_other_brand_is_rejected_even_with_kross_title(self):
        self.load_table(Brand="Orbea")
        with self.assertRaisesRegex(RuntimeError, r"non-KROSS.*KROSS Trans.*Brand: Orbea"):
            self.client._verify_list_snapshots(self.client._page_list_snapshots(), self.spec)

    def test_missing_brand_requires_supplier_at_start_of_title(self):
        for title in ("KROSSING bike", "Other bike with KROSS parts"):
            with self.subTest(title=title):
                self.load_table(Brand="", Product=f'<span class="font-medium" title="{title}">{title}</span>')
                with self.assertRaisesRegex(RuntimeError, "non-KROSS"):
                    self.client._verify_list_snapshots(self.client._page_list_snapshots(), self.spec)

    def test_status_and_stock_checks_remain_active(self):
        for overrides, message in (({"Status": "Published"}, "status filters"),
                                   ({"Qty": "0"}, "out-of-stock")):
            with self.subTest(overrides=overrides):
                self.load_table(**overrides)
                with self.assertRaisesRegex(RuntimeError, message):
                    self.client._verify_list_snapshots(self.client._page_list_snapshots(), self.spec)
        self.load_table(Qty="19")
        with self.assertRaisesRegex(RuntimeError, "in-stock"):
            self.client._verify_list_snapshots(self.client._page_list_snapshots(), PimboFilterSpec(stock="Out of stock"))

    def test_hidden_required_column_reports_columns_action(self):
        self.load_table(["Select", "Image", "Product", "Qty", "Status"])
        with self.assertRaisesRegex(JavascriptException, r"missing columns: brand.*Enable them in Columns"):
            self.client._page_list_snapshots()

    def test_empty_table(self):
        self.load_html('<table><tbody></tbody></table>')
        self.assertEqual(self.client._page_list_snapshots(), [])

    @unittest.skipUnless(os.environ.get("PIMBO_TEST_HTML"), "Optional original HTML attachment")
    def test_original_html_attachment(self):
        self.load_html(Path(os.environ["PIMBO_TEST_HTML"]).read_text(encoding="utf-8"))
        snapshots = self.client._page_list_snapshots()
        self.assertEqual(len(snapshots), 50)
        self.client._verify_list_snapshots(snapshots, self.spec)
        self.assertEqual(snapshots[0]["visible_code"], "KRTR5T28X17W011036")
        self.assertEqual(snapshots[0]["list_stock"], 19)
        self.assertEqual(sum(not row["brand"] for row in snapshots), 5)
        for i, snapshot in enumerate(snapshots):
            self.assertEqual(self.client._row_snapshot(i)[1], snapshot)


if __name__ == "__main__":
    unittest.main()
