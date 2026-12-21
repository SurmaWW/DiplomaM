from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import UUID4

from app.accounts.repository import permits_playback
from app.accounts.routes import CurrentAccount, NO_STORE
from app.catalog.demo import DEMO_CLIP_BITRATES, DEMO_CLIPS
from app.catalog.repository import find_video
from app.dependencies import DatabaseDependency
from app.history.repository import read_history, save_snapshot
from app.history.schema import WatchHistory, WatchSnapshot


api_router = APIRouter(prefix="/history", tags=["Перегляди"])


@api_router.get("", summary="Отримати історію та метрики перегляду")
def watch_history_api(
    response: Response, database: DatabaseDependency, account: CurrentAccount,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> WatchHistory:
    if account is None:
        raise HTTPException(401, "Потрібно увійти", headers=NO_STORE)
    response.headers.update(NO_STORE)
    return read_history(database, account["id"], days, offset, limit)


@api_router.put("/sessions/{session_id}", status_code=204, summary="Записати стан сесії перегляду")
def record_watch_session(
    request: Request, session_id: UUID4, snapshot: WatchSnapshot, database: DatabaseDependency,
    account: CurrentAccount, watch_account: Annotated[str, Header(alias="X-Watch-Account", max_length=32)],
) -> Response:
    if account is None:
        raise HTTPException(401, "Потрібно увійти", headers=NO_STORE)
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Запит із зовнішньої сторінки відхилено", headers=NO_STORE)
    if watch_account != account["id"]:
        raise HTTPException(409, "Сеанс входу змінився. Онови сторінку", headers=NO_STORE)
    video = find_video(database, snapshot.video_slug)
    clip = DEMO_CLIPS.get(snapshot.video_slug)
    if video is None or clip is None:
        raise HTTPException(404, "Відео для відтворення не знайдено", headers=NO_STORE)
    if not permits_playback(account, video["access_tier"]):
        raise HTTPException(403, "Потрібен вищий рівень підписки", headers=NO_STORE)
    if not save_snapshot(
        database, account["id"], str(session_id), snapshot, video["access_tier"], DEMO_CLIP_BITRATES[clip],
    ):
        raise HTTPException(409, "Цей сеанс уже пов’язано з іншим відео", headers=NO_STORE)
    return Response(status_code=204, headers=NO_STORE)


def create_web_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/account/history", response_class=HTMLResponse)
    def history_page(
        request: Request, database: DatabaseDependency, account: CurrentAccount,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    ):
        if account is None:
            return RedirectResponse(request.url_for("login_page"), status_code=303, headers=NO_STORE)
        history = read_history(database, account["id"], days=30, offset=offset, limit=20)
        rows = [
            (session, datetime.fromtimestamp(session["started_at_ms"] / 1000, tz=timezone.utc))
            for session in history["items"]
        ]
        link = request.url_for("history_page")
        next_offset = offset + history["limit"]
        return templates.TemplateResponse(
            request=request, name="history.html", headers=NO_STORE,
            context={
                "metrics": history["metrics"], "rows": rows,
                "previous_url": link.include_query_params(offset=max(offset - history["limit"], 0)) if offset else None,
                "next_url": link.include_query_params(offset=next_offset)
                if next_offset < history["metrics"]["sessions"] and next_offset <= 1_000_000 else None,
            },
        )

    return router
