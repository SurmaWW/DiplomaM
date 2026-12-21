from pathlib import Path as FilePath
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from app.accounts.repository import permits_playback
from app.accounts.routes import CurrentAccount
from app.catalog.demo import DEMO_CLIPS
from app.catalog.repository import find_video, list_genres, list_videos
from app.catalog.schema import CatalogFilters, Genre, TIER_LABELS, Video, VideoPage
from app.dependencies import DatabaseDependency
from app.recommendations.repository import recommend


api_router = APIRouter(prefix="/catalog", tags=["Каталог"])
FiltersDependency = Annotated[CatalogFilters, Depends()]
VideoSlug = Annotated[str, Path(max_length=80)]
DEMO_MEDIA_DIR = FilePath(__file__).resolve().parents[1] / "media"
PRIVATE_MEDIA_HEADERS = {"Cache-Control": "private, no-store"}


@api_router.get("/videos", summary="Отримати каталог відео")
def videos(filters: FiltersDependency, database: DatabaseDependency) -> VideoPage:
    return list_videos(database, filters)


@api_router.get("/genres", summary="Отримати перелік жанрів")
def genres(database: DatabaseDependency) -> list[Genre]:
    return list_genres(database)


@api_router.get("/videos/{slug}", summary="Отримати картку відео")
def video_details(slug: VideoSlug, database: DatabaseDependency) -> Video:
    video = find_video(database, slug)
    if video is None:
        raise HTTPException(404, "Відео не знайдено")
    return video


def create_web_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/catalog", include_in_schema=False)

    @router.get("", response_class=HTMLResponse)
    def catalog_page(request: Request, filters: FiltersDependency, database: DatabaseDependency, account: CurrentAccount):
        result = list_videos(database, filters)
        page_count = (result["total"] + filters.page_size - 1) // filters.page_size
        previous_page = min(filters.page - 1, page_count)
        next_page = filters.page + 1 if filters.page < min(page_count, 10_000) else None
        show_recommendations = filters.page == 1 and not (filters.q.strip() or filters.genre or filters.tier)
        return templates.TemplateResponse(
            request=request,
            name="catalog.html",
            context={
                "result": result,
                "filters": filters,
                "genres": list_genres(database),
                "tier_labels": TIER_LABELS,
                "recommendations": recommend(database, account, limit=3) if show_recommendations else None,
                "page_count": page_count,
                "previous_url": request.url.include_query_params(page=previous_page) if previous_page else None,
                "next_url": request.url.include_query_params(page=next_page) if next_page else None,
            },
            headers=PRIVATE_MEDIA_HEADERS if show_recommendations else None,
        )

    @router.get("/{slug}", response_class=HTMLResponse)
    def video_page(request: Request, slug: VideoSlug, database: DatabaseDependency, account: CurrentAccount):
        video = find_video(database, slug)
        has_demo = video is not None and slug in DEMO_CLIPS
        return templates.TemplateResponse(
            request=request,
            name="video.html",
            context={
                "video": video, "tier_labels": TIER_LABELS, "account": account,
                "has_demo": has_demo, "can_play": has_demo and permits_playback(account, video["access_tier"]),
            },
            status_code=200 if video else 404,
            headers=PRIVATE_MEDIA_HEADERS,
        )

    @router.api_route("/{slug}/playback", methods=["GET", "HEAD"], response_class=FileResponse)
    def video_playback(slug: VideoSlug, database: DatabaseDependency, account: CurrentAccount) -> FileResponse:
        video = find_video(database, slug)
        if video is None or slug not in DEMO_CLIPS:
            raise HTTPException(404, "Відео для відтворення не знайдено", headers=PRIVATE_MEDIA_HEADERS)
        if not permits_playback(account, video["access_tier"]):
            if account is None:
                raise HTTPException(401, "Потрібно увійти", headers=PRIVATE_MEDIA_HEADERS)
            raise HTTPException(403, "Потрібен вищий рівень підписки", headers=PRIVATE_MEDIA_HEADERS)
        return FileResponse(DEMO_MEDIA_DIR / DEMO_CLIPS[slug], media_type="video/mp4", headers=PRIVATE_MEDIA_HEADERS)

    return router
