import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import migrations
from app.accounts import repository
from app.accounts.security import token_hash
from app.catalog.repository import find_video
from app.database import Database


class AccountTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Database(sqlite_path=Path(temporary.name) / "catalog.sqlite3")
        migrations.prepare_database(self.database, demo_data=False)

    def test_existing_catalog_is_preserved_when_upgrading(self):
        old_database = Database(sqlite_path=self.database.sqlite_path.with_name("schema-v1.sqlite3"))
        with patch.object(migrations, "MIGRATIONS", {1: migrations.MIGRATIONS[1]}):
            migrations.prepare_database(old_database, demo_data=True)
        migrations.prepare_database(old_database, demo_data=False)
        self.assertEqual(find_video(old_database, "orbyta")["title"], "Орбіта")
        self.assertTrue(repository.register(old_database, "upgrade@example.test", "test password only"))

    def test_registration_login_and_revocation(self):
        email = "viewer@example.test"
        password = "test password only"
        token = repository.register(self.database, email, password)
        self.assertIsNotNone(token)
        self.assertEqual(repository.find_account(self.database, token)["tier"], "free")
        with self.database.session() as connection:
            stored = connection.execute("SELECT password_hash FROM accounts").fetchone()["password_hash"]
            digest = connection.execute("SELECT token_hash FROM account_sessions").fetchone()["token_hash"]
        self.assertTrue(stored.startswith("scrypt-v1$"))
        self.assertNotIn(password, stored)
        self.assertEqual(digest, token_hash(token))
        self.assertIsNone(repository.register(self.database, email, "other test password"))
        self.assertIsNone(repository.authenticate(self.database, email, "incorrect password"))
        new_session = repository.authenticate(self.database, email, password)
        self.assertIsNotNone(new_session)
        self.assertNotEqual(token, new_session)
        repository.revoke_session(self.database, token)
        self.assertIsNone(repository.find_account(self.database, token))
        self.assertEqual(repository.find_account(self.database, new_session)["email"], email)

    def test_permissions_use_active_subscription_and_expire_with_session(self):
        self.assertTrue(repository.permits_playback(None, "free"))
        self.assertFalse(repository.permits_playback(None, "basic"))
        token = repository.register(self.database, "tiers@example.test", "test password only")
        account_id = repository.find_account(self.database, token)["id"]
        repository.set_demo_subscription(self.database, account_id, "basic")
        basic = repository.find_account(self.database, token)
        self.assertTrue(repository.permits_playback(basic, "basic"))
        self.assertFalse(repository.permits_playback(basic, "premium"))
        repository.set_demo_subscription(self.database, account_id, "premium")
        self.assertTrue(repository.permits_playback(repository.find_account(self.database, token), "premium"))

        with self.database.session() as connection:
            connection.execute("UPDATE subscriptions SET expires_at = $1", (int(time.time()),))
        self.assertEqual(repository.find_account(self.database, token)["tier"], "free")
        with self.database.session() as connection:
            connection.execute("UPDATE account_sessions SET expires_at = $1", (int(time.time()),))
        self.assertIsNone(repository.find_account(self.database, token))
