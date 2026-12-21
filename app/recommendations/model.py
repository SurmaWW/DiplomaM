from collections import Counter
from dataclasses import dataclass
from math import log1p, sqrt
from typing import Literal, TypedDict

from app.accounts.repository import Account, permits_playback
from app.catalog.schema import Video


WINDOW_DAYS = 90
MIN_WATCH_MS = 2000
MIN_SHARED_VIEWERS = 2
MAX_COLLABORATIVE_WEIGHT = 0.65
WEIGHT_OFFSET = 3

Reason = Literal["hybrid", "genre", "co_watch", "popular", "recent"]
Mode = Literal["personalized", "popular", "recent", "empty"]


class Recommendation(TypedDict):
    video: Video
    reason: Reason
    matched_genres: list[str]


class Recommendations(TypedDict):
    mode: Mode
    items: list[Recommendation]


@dataclass(frozen=True)
class Signals:
    watched_ms: dict[str, int]
    viewers: dict[str, int]
    co_views: dict[str, dict[str, int]]


def rank_videos(videos: list[Video], signals: Signals, account: Account | None, limit: int) -> Recommendations:
    watch_weight = {slug: log1p(ms / 1000) for slug, ms in signals.watched_ms.items()}
    profile: Counter[str] = Counter()
    for video in videos:
        genres = video["genres"]
        if video["slug"] in watch_weight and genres:
            per_genre = watch_weight[video["slug"]] / len(genres)
            for genre in genres:
                profile[genre["slug"]] += per_genre

    profile_norm = sqrt(sum(weight * weight for weight in profile.values()))
    total_watch_weight = sum(watch_weight.values())
    alpha = MAX_COLLABORATIVE_WEIGHT * len(watch_weight) / (len(watch_weight) + WEIGHT_OFFSET)
    ranked = []
    for video in videos:
        slug = video["slug"]
        if slug in watch_weight or not permits_playback(account, video["access_tier"]):
            continue

        genres = video["genres"]
        matched = [genre for genre in genres if profile[genre["slug"]] > 0]
        content = sum(profile[genre["slug"]] for genre in matched) / (profile_norm * sqrt(len(genres))) if matched else 0.0
        viewers = signals.viewers.get(slug, 0)
        collaborative = 0.0
        for seed, count in signals.co_views.get(slug, {}).items():
            pair_norm = sqrt(viewers * signals.viewers.get(seed, 0))
            if count >= MIN_SHARED_VIEWERS and pair_norm:
                collaborative += watch_weight.get(seed, 0.0) * count / pair_norm
        if total_watch_weight:
            collaborative /= total_watch_weight

        score = (1 - alpha) * content + alpha * collaborative
        popularity = viewers if viewers >= MIN_SHARED_VIEWERS else 0
        reason: Reason = "recent"
        if content and collaborative:
            reason = "hybrid"
        elif content:
            reason = "genre"
        elif collaborative:
            reason = "co_watch"
        elif popularity:
            reason = "popular"
        item: Recommendation = {"video": video, "reason": reason, "matched_genres": [genre["name"] for genre in matched]}
        ranked.append(((-score, -popularity, -video["release_year"], slug), item))

    ranked.sort(key=lambda result: result[0])
    items = [item for _, item in ranked[:limit]]
    mode: Mode = "empty"
    if items:
        first_reason = items[0]["reason"]
        mode = first_reason if first_reason in ("popular", "recent") else "personalized"
    return {"mode": mode, "items": items}
