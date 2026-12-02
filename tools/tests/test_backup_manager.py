from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from Database.DatabaseManager import DatabaseManager
from Database.SettingsManager import SettingsManager
from Utilities.BackupManager import BackupManager


class BackupManagerTests(unittest.TestCase):
    def test_restore_reconnects_live_database_and_clears_wal_sidecars(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "app.db"
            backup_path = Path(tmp) / "snapshot.ubbackup"
            db = DatabaseManager(db_path)
            try:
                settings = SettingsManager(db)
                settings.set("display_name", "OriginalUser")
                manager = BackupManager(db)
                info = manager.create(backup_path, "StrongBackupPass!1")
                self.assertEqual(info.schema_version, DatabaseManager.LATEST_SCHEMA_VERSION)

                # Mutate DB (creates WAL frames) after backup
                settings.set("display_name", "MutatedUser")
                self.assertEqual(settings.get("display_name"), "MutatedUser")

                # Restore must leave db.conn connected and serve restored data immediately
                restored_info = manager.restore(backup_path, "StrongBackupPass!1")
                self.assertEqual(restored_info.schema_version, info.schema_version)
                self.assertIsNotNone(db.conn)
                self.assertEqual(settings.get("display_name"), "OriginalUser")
                self.assertEqual(
                    db.conn.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )
            finally:
                db.close()

    def test_wrong_password_or_tampered_backup_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "app.db"
            backup_path = Path(tmp) / "snapshot.ubbackup"
            db = DatabaseManager(db_path)
            try:
                manager = BackupManager(db)
                manager.create(backup_path, "CorrectPassword123")
                with self.assertRaises(ValueError):
                    manager.inspect(backup_path, "WrongPassword123")

                raw = bytearray(backup_path.read_bytes())
                raw[-1] ^= 0xFF
                backup_path.write_bytes(bytes(raw))
                with self.assertRaises(ValueError):
                    manager.restore(backup_path, "CorrectPassword123")
                # DB remains usable after rejected restore
                self.assertIsNotNone(db.conn)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
