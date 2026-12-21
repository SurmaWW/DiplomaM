import time

from app.catalog.schema import AccessTier
from app.database import Connection, Database, Row
from app.history.schema import WatchHistory, WatchMetrics, WatchSnapshot


DAY_MS = 24 * 60 * 60 * 1000
TOTAL_COLUMNS = """
    COUNT(*) AS sessions,
    COALESCE(SUM(watched_ms), 0) AS watched_ms,
    COALESCE(SUM(stalled_ms), 0) AS stalled_ms,
    COALESCE(SUM(CAST(watched_ms AS BIGINT) * video_bitrate_bps), 0) AS weighted_bitrate,
    COALESCE(SUM(CASE WHEN access_tier = 'premium' THEN watched_ms ELSE 0 END), 0) AS premium_ms
"""


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def save_snapshot(
    database: Database, account_id: str, session_id: str, snapshot: WatchSnapshot,
    tier: AccessTier, bitrate_bps: int,
) -> bool:
    """Return False if this session identifier already belongs to another video."""
    with database.session() as connection:
        timestamp = now_ms()
        changed = connection.execute(
            """
            INSERT INTO watch_sessions (
                account_id, session_id, video_slug, access_tier, video_bitrate_bps,
                watched_ms, stalled_ms, started_at_ms, updated_at_ms
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $8)
            ON CONFLICT (account_id, session_id) DO UPDATE SET
                watched_ms = excluded.watched_ms,
                stalled_ms = excluded.stalled_ms,
                updated_at_ms = CASE
                    WHEN excluded.updated_at_ms > watch_sessions.updated_at_ms THEN excluded.updated_at_ms
                    ELSE watch_sessions.updated_at_ms
                END
            WHERE watch_sessions.video_slug = excluded.video_slug
              AND watch_sessions.watched_ms <= excluded.watched_ms
              AND watch_sessions.stalled_ms <= excluded.stalled_ms
              AND (watch_sessions.watched_ms < excluded.watched_ms
                   OR watch_sessions.stalled_ms < excluded.stalled_ms)
            RETURNING session_id
            """,
            (account_id, session_id, snapshot.video_slug, tier, bitrate_bps,
             snapshot.watched_ms, snapshot.stalled_ms, timestamp),
        ).fetchone()
        if changed is not None:
            return True
        existing = connection.execute(
            "SELECT video_slug FROM watch_sessions WHERE account_id = $1 AND session_id = $2",
            (account_id, session_id),
        ).fetchone()
        return existing is not None and existing["video_slug"] == snapshot.video_slug


def to_metrics(totals: Row) -> WatchMetrics:
    watched = int(totals["watched_ms"])
    stalled = int(totals["stalled_ms"])
    return {
        "sessions": totals["sessions"],
        "watched_ms": watched,
        "stalled_ms": stalled,
        "buffering_fraction": stalled / (watched + stalled) if watched + stalled else 0.0,
        "average_video_bitrate_bps": int(totals["weighted_bitrate"]) / watched if watched else None,
        "premium_watch_fraction": int(totals["premium_ms"]) / watched if watched else 0.0,
    }


def watch_totals(connection: Connection, account_id: str, start: int, end: int) -> Row:
    return connection.execute(
        f"""
        SELECT {TOTAL_COLUMNS}
        FROM watch_sessions WHERE account_id = $1 AND started_at_ms >= $2 AND started_at_ms < $3
        """,
        (account_id, start, end),
    ).fetchall()[0]


def read_history(database: Database, account_id: str, days: int, offset: int, limit: int) -> WatchHistory:
    end = now_ms() + 1
    start = end - days * DAY_MS
    with database.session() as connection:
        # The list and the aggregate use the same snapshot of the requested period.
        rows = connection.execute(
            f"""
            WITH in_period AS (
                SELECT session_id, video_slug, access_tier, video_bitrate_bps,
                       started_at_ms, updated_at_ms, watched_ms, stalled_ms
                FROM watch_sessions
                WHERE account_id = $1 AND started_at_ms >= $2 AND started_at_ms < $3
            ), totals AS (
                SELECT {TOTAL_COLUMNS} FROM in_period
            ), recent AS (
                SELECT * FROM in_period
                ORDER BY updated_at_ms DESC, session_id
                LIMIT $4 OFFSET $5
            )
            SELECT totals.*, recent.video_slug, recent.access_tier, recent.started_at_ms,
                   recent.watched_ms AS session_watched_ms, recent.stalled_ms AS session_stalled_ms, v.title
            FROM totals
            LEFT JOIN recent ON TRUE
            LEFT JOIN videos AS v ON v.slug = recent.video_slug
            ORDER BY recent.updated_at_ms DESC, recent.session_id
            """,
            (account_id, start, end, limit, offset),
        ).fetchall()
    return {
        "window_start_ms": start,
        "window_end_ms": end,
        "metrics": to_metrics(rows[0]),
        "items": [
            {
                "video_slug": row["video_slug"], "title": row["title"], "access_tier": row["access_tier"],
                "started_at_ms": row["started_at_ms"], "watched_ms": row["session_watched_ms"],
                "stalled_ms": row["session_stalled_ms"],
            }
            for row in rows if row["video_slug"] is not None
        ],
        "offset": offset,
        "limit": limit,
    }
