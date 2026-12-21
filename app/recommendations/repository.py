from app.accounts.repository import Account
from app.catalog.repository import read_catalog
from app.database import Database
from app.history.repository import DAY_MS, now_ms
from app.recommendations.model import MIN_SHARED_VIEWERS, MIN_WATCH_MS, WINDOW_DAYS, Recommendations, Signals, rank_videos


SIGNALS_QUERY = """
    WITH watched AS (
        SELECT account_id, video_slug, SUM(watched_ms) AS watch_ms
        FROM watch_sessions
        WHERE started_at_ms >= $1 AND started_at_ms < $2
        GROUP BY account_id, video_slug
        HAVING SUM(watched_ms) >= $3
    ), personal AS (
        SELECT video_slug, watch_ms FROM watched WHERE account_id = $4
    ), other_viewers AS (
        SELECT account_id, video_slug FROM watched WHERE account_id <> $4
    )
    SELECT 'history' AS kind, video_slug, NULL AS seed_slug, watch_ms AS weight FROM personal
    UNION ALL
    SELECT 'viewers', video_slug, NULL, COUNT(*) FROM other_viewers
    GROUP BY video_slug
    UNION ALL
    SELECT 'pair', candidate.video_slug, seed.video_slug, COUNT(*)
    FROM personal AS seed
    JOIN other_viewers AS watched_seed ON watched_seed.video_slug = seed.video_slug
    JOIN other_viewers AS candidate ON candidate.account_id = watched_seed.account_id
    WHERE candidate.video_slug <> seed.video_slug
    GROUP BY candidate.video_slug, seed.video_slug
    HAVING COUNT(*) >= $5
"""


def recommend(database: Database, account: Account | None, limit: int) -> Recommendations:
    end = now_ms() + 1
    viewer_id = account["id"] if account else ""
    signals = Signals(watched_ms={}, viewers={}, co_views={})
    with database.session() as connection:
        videos = read_catalog(connection)
        rows = connection.execute(
            SIGNALS_QUERY, (end - WINDOW_DAYS * DAY_MS, end, MIN_WATCH_MS, viewer_id, MIN_SHARED_VIEWERS),
        ).fetchall()

    for row in rows:
        slug = row["video_slug"]
        weight = int(row["weight"])
        if row["kind"] == "history":
            signals.watched_ms[slug] = weight
        elif row["kind"] == "viewers":
            signals.viewers[slug] = weight
        else:
            signals.co_views.setdefault(slug, {})[row["seed_slug"]] = weight
    return rank_videos(videos, signals, account, limit)
