from dataclasses import dataclass
from typing import Annotated, Literal, TypedDict

from fastapi import Query


AccessTier = Literal["free", "basic", "premium"]

TIER_LABELS: dict[AccessTier, str] = {
    "free": "Вільний доступ",
    "basic": "Базова підписка",
    "premium": "Преміум-підписка",
}


@dataclass(frozen=True)
class CatalogFilters:
    q: Annotated[str, Query(max_length=100)] = ""
    genre: Annotated[str, Query(max_length=60, pattern=r"^[a-z0-9-]*$")] = ""
    tier: Literal["", "free", "basic", "premium"] = ""
    page: Annotated[int, Query(ge=1, le=10_000)] = 1
    page_size: Annotated[int, Query(ge=1, le=48)] = 6


class Genre(TypedDict):
    slug: str
    name: str


class Video(TypedDict):
    slug: str
    title: str
    description: str
    release_year: int
    duration_seconds: int
    access_tier: AccessTier
    genres: list[Genre]


class VideoPage(TypedDict):
    items: list[Video]
    total: int
    page: int
    page_size: int
