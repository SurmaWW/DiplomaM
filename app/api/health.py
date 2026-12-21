from typing import Literal, TypedDict

from fastapi import APIRouter


class HealthStatus(TypedDict):
    status: Literal["ok"]


router = APIRouter(tags=["Стан сервера"])


@router.get("/health", summary="Перевірити доступність API")
async def health() -> HealthStatus:
    return {"status": "ok"}

