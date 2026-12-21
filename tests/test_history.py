import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError

from app.accounts.repository import find_account, register
from app.database import Database
from app.history.repository import DAY_MS, read_history, save_snapshot
from app.history.schema import WatchSnapshot
from app.migrations import prepare_database


def snapshot(slug, watched, stalled=0):
    return WatchSnapshot(video_slug=slug, watched_ms=watched, stalled_ms=stalled)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Database(sqlite_path=Path(directory.name) / "history.sqlite3")
        prepare_database(self.database, demo_data=True)
        token = register(self.database, "history@example.test", "a test password")
        self.account_id = find_account(self.database, token)["id"]

    def test_duplicates_and_out_of_order_snapshots_do_not_inflate_history(self):
        session_id = str(uuid4())
        snapshots = [snapshot("orbyta", 9000, 1100), snapshot("orbyta", 6000, 500)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = pool.map(
                lambda report: save_snapshot(self.database, self.account_id, session_id, report, "premium", 200_000),
                snapshots,
            )
            self.assertTrue(all(results))
        self.assertTrue(save_snapshot(self.database, self.account_id, session_id, snapshots[0], "premium", 200_000))
        self.assertFalse(save_snapshot(
            self.database, self.account_id, session_id, snapshot("atlas-vitru", 10_000), "basic", 6000,
        ))
        history = read_history(self.database, self.account_id, 30, 0, 20)
        self.assertEqual(history["metrics"]["sessions"], 1)
        self.assertEqual(history["metrics"]["watched_ms"], 9000)
        self.assertEqual(history["metrics"]["stalled_ms"], 1100)
        self.assertEqual(history["items"][0]["video_slug"], "orbyta")

    def test_metrics_use_the_requested_window_and_are_independent_of_pagination(self):
        other_token = register(self.database, "other-history@example.test", "a test password")
        other_account = find_account(self.database, other_token)["id"]
        with patch("app.history.repository.now_ms", return_value=60 * DAY_MS):
            for account, event, tier, bitrate in (
                (self.account_id, snapshot("orbyta", 6000, 2000), "premium", 400_000),
                (self.account_id, snapshot("misto-na-vodi", 2000), "free", 200_000),
                (other_account, snapshot("orbyta", 7000), "premium", 400_000),
            ):
                save_snapshot(self.database, account, str(uuid4()), event, tier, bitrate)
        with patch("app.history.repository.now_ms", return_value=90 * DAY_MS):
            old = read_history(self.database, self.account_id, 30, 0, 20)
        with patch("app.history.repository.now_ms", return_value=61 * DAY_MS):
            recent = read_history(self.database, self.account_id, 30, 0, 1)
        self.assertEqual(old["metrics"]["sessions"], 0)
        self.assertIsNone(old["metrics"]["average_video_bitrate_bps"])
        self.assertEqual(len(recent["items"]), 1)
        self.assertEqual(recent["metrics"], {
            "sessions": 2, "watched_ms": 8000, "stalled_ms": 2000,
            "buffering_fraction": 0.2, "average_video_bitrate_bps": 350_000.0,
            "premium_watch_fraction": 0.75,
        })

    def test_snapshot_rejects_bad_durations_and_client_supplied_price_factors(self):
        for fields in (
            {"watched_ms": 0, "stalled_ms": 0},
            {"watched_ms": 1, "stalled_ms": -1},
            {"watched_ms": True, "stalled_ms": 0},
            {"watched_ms": 50_000_000, "stalled_ms": 50_000_000},
            {"watched_ms": 1, "stalled_ms": 0, "access_tier": "premium"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                WatchSnapshot(video_slug="orbyta", **fields)
