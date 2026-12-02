from __future__ import annotations

import ctypes
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from Database.DatabaseManager import DatabaseManager
from Database.SessionManager import SessionManager
from Managers.EarningsManager import EarningsManager
from Managers.SpotifyManager import SpotifyManager, SpotifyNotConnectedError
from Utilities.Updater import fetch_update_manifest, is_newer_version, run_installer


class SpotifyAndUpdaterTests(unittest.TestCase):
    def test_spotify_record_play_deduplicates_within_30s(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "spotify.db")
            try:
                em = EarningsManager(db, local_tz=timezone.utc)
                em.start_session("stopwatch", now=datetime(2026, 5, 1, 9, 55, 0, tzinfo=timezone.utc))
                sm = SessionManager(db, session_file=Path(tmp) / "session.dat")
                mgr = SpotifyManager(db, session_manager=sm)
                try:
                    play = {
                        "played_at": "2026-05-01T10:00:00Z",
                        "track": {
                            "id": "track-1",
                            "name": "Test Song",
                            "duration_ms": 180000,
                            "artists": [{"id": "a1", "name": "Artist One"}],
                            "album": {"name": "Album One"},
                        },
                    }
                    self.assertTrue(mgr._record_play_item(play))
                    # Same play recorded again should deduplicate cleanly
                    self.assertFalse(mgr._record_play_item(play))
                    count = db.conn.execute("SELECT COUNT(*) FROM spotify_plays").fetchone()[0]
                    self.assertEqual(count, 1)
                finally:
                    mgr.close()
            finally:
                db.close()

    def test_spotify_disconnect_prevents_inflight_refresh_resurrection(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DatabaseManager(Path(tmp) / "spotify_disc.db")
            try:
                em = EarningsManager(db, local_tz=timezone.utc)
                em.start_session("stopwatch", now=datetime(2026, 5, 1, 9, 55, 0, tzinfo=timezone.utc))
                sm = SessionManager(db, session_file=Path(tmp) / "session.dat")
                mgr = SpotifyManager(db, session_manager=sm)
                try:
                    mgr._save_connection("initial-refresh")
                    self.assertTrue(mgr.is_connected())

                    def fake_token_request(_payload):
                        # Simulate disconnect happening while token request is in flight
                        mgr.disconnect()
                        return {"access_token": "tok", "expires_in": 3600, "refresh_token": "rotated"}

                    mgr._token_request = fake_token_request
                    with self.assertRaises(SpotifyNotConnectedError):
                        mgr.refresh_access_token(force=True)
                    self.assertFalse(mgr.is_connected())
                finally:
                    mgr.close()
            finally:
                db.close()

    def test_updater_rejects_untrusted_hosts_and_http(self):
        with self.assertRaises(ValueError):
            fetch_update_manifest("http://github.com/org/repo/latest.json")
        with self.assertRaises(ValueError):
            fetch_update_manifest("https://evil.example.com/latest.json")
        self.assertTrue(is_newer_version("1.9.0", "2.0.0"))
        self.assertFalse(is_newer_version("2.0.0", "2.0.0"))

    @unittest.skipUnless(sys.platform == "win32", "Windows-only ShellExecuteW test")
    def test_updater_shellexecutew_handles_high_bit_x64_return_value(self):
        with tempfile.NamedTemporaryFile(suffix=".exe", delete=False) as f:
            exe_path = f.name
        try:
            fake_fn = mock.MagicMock(return_value=0x80000042)
            fake_shell32 = mock.MagicMock()
            fake_shell32.ShellExecuteW = fake_fn
            with mock.patch.object(ctypes.windll, "shell32", fake_shell32):
                run_installer(exe_path, silent=True)
            self.assertEqual(fake_fn.restype, ctypes.c_void_p)
        finally:
            Path(exe_path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
