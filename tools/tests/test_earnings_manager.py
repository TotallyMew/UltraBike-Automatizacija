from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from Database.DatabaseManager import DatabaseManager
from Managers.EarningsManager import EarningsManager


class EarningsManagerTests(unittest.TestCase):
    def test_entries_bulk_and_timer_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "earnings.db")
            try:
                t0 = datetime(2026, 5, 1, 9, 0, 0, tzinfo=timezone.utc)
                mgr = EarningsManager(db, local_tz=timezone.utc)

                brands = mgr.list_brands()
                self.assertTrue(len(brands) > 0)
                brand_id = brands[0]["id"]

                # Start stopwatch session
                session_id = mgr.start_session("stopwatch", now=t0)
                snap = mgr.timer_snapshot(now=t0)
                self.assertEqual(snap.status, "running")
                self.assertEqual(snap.id, session_id)

                # Record an entry while running
                t1 = t0 + timedelta(minutes=10)
                entry_id = mgr.create_entry(
                    sku="ORBEA-TEST-1",
                    product_type="bicycle",
                    brand_id=brand_id,
                    session_id=session_id,
                    now=t1,
                )
                self.assertGreater(entry_id, 0)

                # Pause and advance 5 minutes (paused time must not count)
                paused = mgr.pause_session(now=t1)
                self.assertEqual(paused.status, "paused")
                self.assertAlmostEqual(paused.elapsed_seconds, 600.0, places=1)

                t2 = t1 + timedelta(minutes=5)
                resumed = mgr.resume_session(now=t2)
                self.assertEqual(resumed.status, "running")

                t3 = t2 + timedelta(minutes=5)
                finished = mgr.finish_session(now=t3)
                self.assertEqual(finished["status"], "completed")
                self.assertAlmostEqual(finished["elapsed_seconds"], 900.0, places=1)
                self.assertEqual(finished["product_count"], 1)

                # Bulk create skips duplicate SKUs when allow_duplicates=False
                bulk = mgr.bulk_create_entries(
                    [{"sku": "ORBEA-TEST-1"}, {"sku": "ORBEA-TEST-2"}, {"sku": "ORBEA-TEST-3"}],
                    "bicycle",
                    brand_id=brand_id,
                    allow_duplicates=False,
                    now=t3,
                )
                self.assertEqual(bulk.count, 2)
                self.assertEqual(len(bulk.skipped_skus), 1)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
