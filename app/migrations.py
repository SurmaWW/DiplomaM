from app.catalog.demo import seed_demo_catalog
from app.database import Database


MIGRATIONS = {
    1: (
        """
        CREATE TABLE genres (
            slug VARCHAR(60) PRIMARY KEY NOT NULL,
            name VARCHAR(100) NOT NULL
        )
        """,
        """
        CREATE TABLE videos (
            slug VARCHAR(80) PRIMARY KEY NOT NULL,
            title VARCHAR(200) NOT NULL,
            description TEXT NOT NULL,
            release_year INTEGER NOT NULL CHECK (release_year BETWEEN 1 AND 9999),
            duration_seconds INTEGER NOT NULL CHECK (duration_seconds > 0),
            access_tier VARCHAR(10) NOT NULL CHECK (access_tier IN ('free', 'basic', 'premium')),
            search_text TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE video_genres (
            video_slug VARCHAR(80) NOT NULL REFERENCES videos (slug) ON DELETE CASCADE,
            genre_slug VARCHAR(60) NOT NULL REFERENCES genres (slug) ON DELETE CASCADE,
            PRIMARY KEY (video_slug, genre_slug)
        )
        """,
        "CREATE INDEX videos_by_release ON videos (release_year DESC, slug)",
        "CREATE INDEX videos_by_tier ON videos (access_tier, release_year DESC, slug)",
        "CREATE INDEX videos_by_genre ON video_genres (genre_slug, video_slug)",
    ),
    2: (
        """
        CREATE TABLE accounts (
            id VARCHAR(32) PRIMARY KEY NOT NULL,
            email VARCHAR(254) UNIQUE NOT NULL,
            password_hash VARCHAR(160) NOT NULL
        )
        """,
        """
        CREATE TABLE account_sessions (
            token_hash VARCHAR(64) PRIMARY KEY NOT NULL,
            account_id VARCHAR(32) NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
            expires_at BIGINT NOT NULL
        )
        """,
        "CREATE INDEX account_sessions_by_expiration ON account_sessions (expires_at)",
        """
        CREATE TABLE subscriptions (
            account_id VARCHAR(32) PRIMARY KEY NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
            tier VARCHAR(10) NOT NULL CHECK (tier IN ('basic', 'premium')),
            expires_at BIGINT NOT NULL
        )
        """,
    ),
    3: (
        """
        CREATE TABLE watch_sessions (
            account_id VARCHAR(32) NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
            session_id VARCHAR(36) NOT NULL,
            video_slug VARCHAR(80) NOT NULL REFERENCES videos (slug) ON DELETE CASCADE,
            access_tier VARCHAR(10) NOT NULL CHECK (access_tier IN ('free', 'basic', 'premium')),
            video_bitrate_bps INTEGER NOT NULL CHECK (video_bitrate_bps > 0),
            watched_ms INTEGER NOT NULL CHECK (watched_ms > 0),
            stalled_ms INTEGER NOT NULL CHECK (stalled_ms >= 0),
            started_at_ms BIGINT NOT NULL,
            updated_at_ms BIGINT NOT NULL,
            CHECK (watched_ms + stalled_ms <= 86400000),
            PRIMARY KEY (account_id, session_id)
        )
        """,
        "CREATE INDEX watch_sessions_by_account_start ON watch_sessions (account_id, started_at_ms)",
    ),
    4: (
        """
        CREATE TABLE pricing_renewals (
            account_id VARCHAR(32) NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
            tier VARCHAR(10) NOT NULL CHECK (tier IN ('basic', 'premium')),
            previous_expiry BIGINT NOT NULL,
            confirmed_at BIGINT NOT NULL,
            coefficient VARCHAR(64) NOT NULL,
            price_minor INTEGER NOT NULL CHECK (price_minor >= 0),
            quote_snapshot TEXT NOT NULL,
            PRIMARY KEY (account_id, tier, previous_expiry)
        )
        """,
    ),
    5: (
        "CREATE INDEX watch_sessions_by_start ON watch_sessions (started_at_ms, account_id, video_slug)",
    ),
}


def prepare_database(database: Database, demo_data: bool) -> None:
    with database.session() as connection:
        if database.postgres_url:
            # Serialize schema changes shared by multiple application processes.
            connection.execute("SELECT pg_advisory_xact_lock(1980356994)")
        else:
            connection.execute("BEGIN IMMEDIATE")
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)")
        applied = {
            row["version"] for row in connection.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, statements in sorted(MIGRATIONS.items()):
            if version in applied:
                continue
            for statement in statements:
                connection.execute(statement)
            connection.execute("INSERT INTO schema_migrations (version) VALUES ($1)", (version,))
        if demo_data:
            seed_demo_catalog(connection)
