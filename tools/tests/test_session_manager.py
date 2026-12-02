from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from Database.DatabaseManager import DatabaseManager
from Database.SessionManager import SessionManager


class SessionManagerTests(unittest.TestCase):
    def test_store_credentials_refuses_mismatched_master_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "vault.db")
            try:
                sm = SessionManager(db, session_file=Path(tmp) / "session.dat")
                sm.set_master_password("MasterPass1!")
                sm.store_external_credentials("basso", "user1", "secret1", "MasterPass1!")

                with self.assertRaises(ValueError):
                    sm.store_credentials("admin@example.com", "adminpass", "WrongMaster!")

                # Original master password & external credentials remain intact
                self.assertTrue(sm.verify_master_password("MasterPass1!"))
                self.assertEqual(
                    sm.get_external_credentials("basso", "MasterPass1!"),
                    ("user1", "secret1"),
                )

                # Matching master password succeeds
                sm.store_credentials("admin@example.com", "adminpass", "MasterPass1!")
                self.assertEqual(
                    sm.get_credentials("MasterPass1!"),
                    ("admin@example.com", "adminpass"),
                )
            finally:
                db.close()

    def test_atomic_session_create_validate_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "session.db")
            try:
                sm = SessionManager(db, session_file=Path(tmp) / "session.dat")
                sm.create_session("user@ultrabike.lt", "pw123")
                self.assertTrue(sm.validate_session())
                self.assertEqual(
                    sm.get_credentials_from_session(),
                    ("user@ultrabike.lt", "pw123"),
                )
                sm.clear_session()
                self.assertFalse(sm.validate_session())
                # Clearing twice must be a safe no-op
                sm.clear_session()
            finally:
                db.close()

    def test_public_secret_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "secret.db")
            try:
                sm = SessionManager(db, session_file=Path(tmp) / "session.dat")
                protected = sm.encrypt_secret("refresh-token-xyz")
                self.assertNotEqual(protected, "refresh-token-xyz")
                self.assertEqual(sm.decrypt_secret(protected), "refresh-token-xyz")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
