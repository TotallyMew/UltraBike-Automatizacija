from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from Database.DatabaseManager import DatabaseManager
from Database.SettingsManager import SettingsManager


class DatabaseConcurrencyTests(unittest.TestCase):
    def test_concurrent_transactions_do_not_collide(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "concurrent.db")
            errors: list[BaseException] = []
            try:
                def writer(worker_id: int) -> None:
                    try:
                        for i in range(40):
                            with db.conn:
                                db.conn.execute(
                                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                                    (f"k_{worker_id}_{i}", str(i)),
                                )
                            row = db.conn.execute(
                                "SELECT value FROM settings WHERE key = ?",
                                (f"k_{worker_id}_{i}",),
                            ).fetchone()
                            self.assertEqual(row["value"], str(i))
                    except BaseException as exc:
                        errors.append(exc)

                threads = [threading.Thread(target=writer, args=(idx,)) for idx in range(8)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=30)

                self.assertEqual(errors, [])
                count = db.conn.execute(
                    "SELECT COUNT(*) FROM settings WHERE key LIKE 'k_%'"
                ).fetchone()[0]
                self.assertEqual(count, 320)
            finally:
                db.close()

    def test_busy_timeout_matches_connect_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "busy.db")
            try:
                busy_timeout = int(db.conn.execute("PRAGMA busy_timeout").fetchone()[0])
                self.assertGreaterEqual(busy_timeout, 30000)
            finally:
                db.close()

    def test_ensure_column_does_not_commit_inside_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "atomic.db")
            try:
                settings = SettingsManager(db)
                settings.set("probe_key", "before")
                with self.assertRaises(RuntimeError):
                    with db.conn:
                        db.conn.execute(
                            "UPDATE settings SET value = 'mutated' WHERE key = 'probe_key'"
                        )
                        db._ensure_column("work_sessions", "quest_kind", "TEXT")
                        raise RuntimeError("abort migration")
                self.assertEqual(settings.get("probe_key"), "before")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
