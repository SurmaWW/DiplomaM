from typing import Self, TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.catalog.schema import AccessTier


MAX_SESSION_MS = 24 * 60 * 60 * 1000


class WatchSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    video_slug: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$")
    watched_ms: int = Field(ge=1, le=MAX_SESSION_MS)
    stalled_ms: int = Field(ge=0, le=MAX_SESSION_MS)

    @model_validator(mode="after")
    def limit_total_duration(self) -> Self:
        if self.watched_ms + self.stalled_ms > MAX_SESSION_MS:
            raise ValueError("A watch session cannot exceed 24 hours")
        return self


class WatchSession(TypedDict):
    video_slug: str
    title: str
    access_tier: AccessTier
    started_at_ms: int
    watched_ms: int
    stalled_ms: int


class WatchMetrics(TypedDict):
    sessions: int
    watched_ms: int
    stalled_ms: int
    buffering_fraction: float
    average_video_bitrate_bps: float | None
    premium_watch_fraction: float


class WatchHistory(TypedDict):
    window_start_ms: int
    window_end_ms: int
    metrics: WatchMetrics
    items: list[WatchSession]
    offset: int
    limit: int
