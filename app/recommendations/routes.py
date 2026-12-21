from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.accounts.routes import CurrentAccount, NO_STORE
from app.dependencies import DatabaseDependency
from app.recommendations.model import Recommendations
from app.recommendations.repository import recommend


router = APIRouter(tags=["Рекомендації"])


@router.get("/recommendations", summary="Отримати добірку доступних відео")
def get_recommendations(
    response: Response, database: DatabaseDependency, account: CurrentAccount,
    limit: Annotated[int, Query(ge=1, le=20)] = 6,
) -> Recommendations:
    response.headers.update(NO_STORE)
    return recommend(database, account, limit)
