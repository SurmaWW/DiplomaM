import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from app.accounts.repository import find_account, register, set_demo_subscription
from app.catalog.demo import VIDEOS
from app.database import Database
from app.history.repository import DAY_MS, now_ms, save_snapshot
from app.history.schema import WatchSnapshot
from app.migrations import prepare_database
from app.recommendations.repository import recommend


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Database(sqlite_path=Path(temporary.name) / "recommendations.sqlite3")
        prepare_database(self.database, demo_data=True)

    def account(self, name, tier="free"):
        token = register(self.database, f"{name}@example.test", "a test password")
        account = find_account(self.database, token)
        set_demo_subscription(self.database, account["id"], tier)
        return find_account(self.database, token)

    def watch(self, account, slug, watched_ms=4000):
        save_snapshot(self.database, account["id"], str(uuid4()), WatchSnapshot(
            video_slug=slug, watched_ms=watched_ms, stalled_ms=0,
        ), "free", 100_000)

    def test_guest_and_new_account_get_recent_or_popular_accessible_videos(self):
        initial = recommend(self.database, None, limit=3)
        self.assertEqual(initial["mode"], "recent")
        self.assertEqual(initial["items"][0]["video"]["slug"], "misto-na-vodi")
        self.assertTrue(all(item["video"]["access_tier"] == "free" for item in initial["items"]))

        for name in ("first", "second"):
            viewer = self.account(name)
            self.watch(viewer, "maisternia-tyshi")
        cold = recommend(self.database, self.account("new"), limit=1)
        self.assertEqual(cold["mode"], "popular")
        self.assertEqual(cold["items"][0]["video"]["slug"], "maisternia-tyshi")

    def test_personal_genres_and_qualified_co_views_respect_subscription(self):
        viewer = self.account("viewer", "basic")
        self.watch(viewer, "misto-na-vodi", 1000)
        self.watch(viewer, "misto-na-vodi", 1000)
        for name in ("first", "second"):
            neighbor = self.account(name, "premium")
            self.watch(neighbor, "misto-na-vodi")
            self.watch(neighbor, "nichna-zmina")
            self.watch(neighbor, "orbyta")
            self.watch(neighbor, "atlas-vitru")
        result = recommend(self.database, viewer, limit=8)
        items = {item["video"]["slug"]: item for item in result["items"]}
        self.assertEqual(result["mode"], "personalized")
        self.assertEqual(items["maisternia-tyshi"]["reason"], "genre")
        self.assertEqual(items["nichna-zmina"]["reason"], "co_watch")
        self.assertEqual(items["atlas-vitru"]["reason"], "hybrid")
        self.assertIn("Документальне кіно", items["atlas-vitru"]["matched_genres"])
        self.assertNotIn("misto-na-vodi", items)
        self.assertNotIn("orbyta", items)

    def test_expired_history_and_single_other_viewer_do_not_personalize(self):
        viewer = self.account("viewer", "basic")
        neighbor = self.account("other", "basic")
        with patch("app.history.repository.now_ms", return_value=now_ms() - 91 * DAY_MS):
            self.watch(viewer, "misto-na-vodi")
        self.watch(viewer, "atlas-vitru", 1999)
        self.watch(neighbor, "misto-na-vodi")
        self.watch(neighbor, "nichna-zmina")
        result = recommend(self.database, viewer, limit=8)
        self.assertEqual(result["mode"], "recent")
        self.assertTrue(all(item["reason"] == "recent" for item in result["items"]))
        self.assertEqual(result["items"][0]["video"]["slug"], "misto-na-vodi")

    def test_fully_watched_catalog_returns_empty_collection(self):
        viewer = self.account("viewer")
        for video in VIDEOS:
            if video["access_tier"] == "free":
                self.watch(viewer, video["slug"])
        self.assertEqual(recommend(self.database, viewer, limit=6), {"mode": "empty", "items": []})
