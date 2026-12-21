import unicodedata
from collections.abc import Iterable

from app.catalog.schema import CatalogFilters, Genre, Video, VideoPage
from app.database import Connection, Database, Row


VIDEO_GENRES = """
    LEFT JOIN video_genres AS vg ON vg.video_slug = v.slug
    LEFT JOIN genres AS g ON g.slug = vg.genre_slug
"""
VIDEO_COLUMNS = "v.slug, v.title, v.description, v.release_year, v.duration_seconds, v.access_tier"


def normalize_search(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold().replace("’", "'").replace("ʼ", "'")


def list_genres(database: Database) -> list[Genre]:
    with database.session() as connection:
        rows = connection.execute("SELECT slug, name FROM genres ORDER BY name, slug").fetchall()
    return [dict(row) for row in rows]


def list_videos(database: Database, filters: CatalogFilters) -> VideoPage:
    conditions = []
    params = []
    search = normalize_search(filters.q.strip())
    if search:
        pattern = search.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        params.append(f"%{pattern}%")
        conditions.append(f"v.search_text LIKE ${len(params)} ESCAPE '!'")
    if filters.genre:
        params.append(filters.genre)
        conditions.append(
            f"EXISTS (SELECT 1 FROM video_genres WHERE video_slug = v.slug "
            f"AND genre_slug = ${len(params)})"
        )
    if filters.tier:
        params.append(filters.tier)
        conditions.append(f"v.access_tier = ${len(params)}")

    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
    offset = (filters.page - 1) * filters.page_size
    page_query = f"""
        WITH page_items AS (
            SELECT slug, title, description, release_year, duration_seconds, access_tier
            FROM videos AS v
            {where_clause}
            ORDER BY v.release_year DESC, v.slug
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
        ), matching_count AS (
            SELECT COUNT(*) AS total FROM videos AS v {where_clause}
        )
        SELECT matching_count.total, v.*, g.slug AS genre_slug, g.name AS genre_name
        FROM matching_count
        LEFT JOIN page_items AS v ON TRUE
        {VIDEO_GENRES}
        ORDER BY v.release_year DESC, v.slug, g.name, g.slug
    """
    with database.session() as connection:
        rows = connection.execute(page_query, (*params, filters.page_size, offset)).fetchall()
    return {
        "items": collect_videos(rows) if rows[0]["slug"] is not None else [],
        "total": rows[0]["total"],
        "page": filters.page,
        "page_size": filters.page_size,
    }


def find_video(database: Database, slug: str) -> Video | None:
    query = f"""
        SELECT {VIDEO_COLUMNS}, g.slug AS genre_slug, g.name AS genre_name
        FROM videos AS v
        {VIDEO_GENRES}
        WHERE v.slug = $1
        ORDER BY g.name, g.slug
    """
    with database.session() as connection:
        rows = connection.execute(query, (slug,)).fetchall()
    videos = collect_videos(rows)
    return videos[0] if videos else None


def read_catalog(connection: Connection) -> list[Video]:
    rows = connection.execute(f"""
        SELECT {VIDEO_COLUMNS}, g.slug AS genre_slug, g.name AS genre_name
        FROM videos AS v
        {VIDEO_GENRES}
        ORDER BY v.slug, g.name, g.slug
        """).fetchall()
    return collect_videos(rows)


def collect_videos(rows: Iterable[Row]) -> list[Video]:
    videos: dict[str, Video] = {}
    for row in rows:
        slug = row["slug"]
        if slug not in videos:
            videos[slug] = {
                "slug": slug,
                "title": row["title"],
                "description": row["description"],
                "release_year": row["release_year"],
                "duration_seconds": row["duration_seconds"],
                "access_tier": row["access_tier"],
                "genres": [],
            }
        if row["genre_slug"] is not None:
            videos[slug]["genres"].append({"slug": row["genre_slug"], "name": row["genre_name"]})
    return list(videos.values())
