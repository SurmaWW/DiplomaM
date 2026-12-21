import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from app.catalog.demo import ORIGINAL_DESCRIPTIONS
from app.catalog.legacy_demo import PREVIOUS_VIDEO_COPY
from app.catalog.repository import find_video, list_genres, list_videos
from app.catalog.schema import CatalogFilters
from app.database import Database
from app.migrations import prepare_database


class CatalogTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Database(sqlite_path=Path(directory.name) / "catalog.sqlite3")

    def test_migration_and_demo_seed_can_run_concurrently(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            jobs = [workers.submit(prepare_database, self.database, True) for _ in range(2)]
            for job in jobs:
                job.result()

        with self.database.session() as connection:
            migrations = connection.execute("SELECT version FROM schema_migrations").fetchall()
        self.assertEqual(sorted(row["version"] for row in migrations), [1, 2, 3, 4, 5])
        self.assertEqual(list_videos(self.database, CatalogFilters())["total"], 32)
        self.assertEqual(len(list_genres(self.database)), 9)

    def test_seed_refreshes_old_catalog_copy_and_preserves_edited_entries(self):
        prepare_database(self.database, demo_data=True)
        with self.database.session() as connection:
            connection.execute(
                "UPDATE videos SET description = $1, search_text = $2 WHERE slug = $3",
                (ORIGINAL_DESCRIPTIONS["atlas-vitru"], "старий пошуковий текст", "atlas-vitru"),
            )
            connection.execute(
                "UPDATE videos SET description = $1, search_text = $2 WHERE slug = $3",
                ("Опис редактора", "опис редактора", "orbyta"),
            )
            old_title, old_description = PREVIOUS_VIDEO_COPY["zakrytyi-efir"]
            connection.execute(
                "UPDATE videos SET title = $1, description = $2, search_text = $3 WHERE slug = $4",
                (old_title, old_description, "старий пошуковий текст", "zakrytyi-efir"),
            )
        prepare_database(self.database, demo_data=True)

        renamed = list_videos(self.database, CatalogFilters(q="Зникло з ефіру", tier="premium"))
        self.assertEqual([video["slug"] for video in renamed["items"]], ["zakrytyi-efir"])
        self.assertNotEqual(find_video(self.database, "zakrytyi-efir")["description"], old_description)
        updated = list_videos(self.database, CatalogFilters(q="метеостанції", tier="basic"))
        self.assertEqual([video["slug"] for video in updated["items"]], ["atlas-vitru"])
        self.assertEqual(find_video(self.database, "orbyta")["description"], "Опис редактора")

    def test_search_combines_ukrainian_query_genre_and_access_tier(self):
        prepare_database(self.database, demo_data=True)
        filters = CatalogFilters(q="  ПАМ'ЯТЬ  ", genre="documentary", tier="free", page_size=1)
        result = list_videos(self.database, filters)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["slug"], "pamiat-riky")
        self.assertEqual(len(result["items"][0]["genres"]), 2)

    def test_search_treats_wildcards_as_literal_characters(self):
        prepare_database(self.database, demo_data=True)
        for marker in ("%", "_", "!"):
            with self.subTest(marker=marker):
                result = list_videos(self.database, CatalogFilters(q=marker))
                self.assertEqual(result["total"], 0)
                self.assertEqual(result["items"], [])

    def test_pagination_counts_videos_instead_of_genre_links(self):
        prepare_database(self.database, demo_data=True)
        first = list_videos(self.database, CatalogFilters(page_size=2))
        second = list_videos(self.database, CatalogFilters(page=2, page_size=2))
        missing = list_videos(self.database, CatalogFilters(page=17, page_size=2))
        self.assertEqual([video["slug"] for video in first["items"]], ["misto-na-vodi", "orbyta"])
        self.assertEqual([video["slug"] for video in second["items"]], ["atlas-vitru", "desiat-khvylyn-do-poizda"])
        self.assertEqual(missing["total"], 32)
        self.assertEqual(missing["items"], [])

    def test_empty_database_and_missing_video(self):
        prepare_database(self.database, demo_data=False)
        self.assertEqual(list_genres(self.database), [])
        self.assertEqual(list_videos(self.database, CatalogFilters())["total"], 0)
        self.assertIsNone(find_video(self.database, "orbyta"))

    def test_detail_and_foreign_key_constraint(self):
        prepare_database(self.database, demo_data=True)
        video = find_video(self.database, "orbyta")
        self.assertEqual(video["access_tier"], "premium")
        self.assertEqual({genre["slug"] for genre in video["genres"]}, {"mystery", "sci-fi"})
        with self.assertRaises(sqlite3.IntegrityError), self.database.session() as connection:
            connection.execute(
                "INSERT INTO video_genres (video_slug, genre_slug) VALUES ($1, $2)",
                ("missing", "sci-fi"),
            )
