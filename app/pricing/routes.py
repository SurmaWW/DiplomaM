from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.accounts.routes import CurrentAccount, NO_STORE, VerifiedForm, render_form_page
from app.catalog.schema import TIER_LABELS
from app.dependencies import DatabaseDependency
from app.pricing.service import PricingOverview, QuoteChanged, confirm_demo_renewal, overview


api_router = APIRouter(prefix="/pricing", tags=["Ціноутворення"])


@api_router.get("/quote", summary="Отримати поточний розрахунок і останні тестові продовження")
def personal_quote(response: Response, database: DatabaseDependency, account: CurrentAccount) -> PricingOverview:
    if account is None:
        raise HTTPException(401, "Потрібно увійти", headers=NO_STORE)
    response.headers.update(NO_STORE)
    return overview(database, account["id"])


def money(minor: int, *, currency: bool = True) -> str:
    amount = f"{minor // 100},{minor % 100:02d}"
    return f"{amount} грн" if currency else amount


def decimal_text(value: Decimal, digits: int = 2) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def utc_date(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%d.%m.%Y %H:%M")


def create_web_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/account/pricing", include_in_schema=False)

    def redirect(request: Request, route: str) -> RedirectResponse:
        return RedirectResponse(request.url_for(route), status_code=303, headers=NO_STORE)

    def render(request: Request, database: DatabaseDependency, account_id: str, *, changed: bool = False) -> Response:
        result = overview(database, account_id)
        context = {
            "result": result, "quote": result.quote, "tier_labels": TIER_LABELS,
            "demo_plans": request.app.state.demo_plans, "changed": changed,
            "money": money, "decimal_text": decimal_text, "utc_date": utc_date,
        }
        return render_form_page(templates, request, "pricing.html", context, 409 if changed else 200)

    @router.get("", response_class=HTMLResponse)
    def pricing_page(request: Request, database: DatabaseDependency, account: CurrentAccount):
        if account is None:
            return redirect(request, "login_page")
        return render(request, database, account["id"])

    @router.post("/renew")
    def renew(request: Request, form: VerifiedForm, database: DatabaseDependency, account: CurrentAccount):
        if not request.app.state.demo_plans:
            raise HTTPException(404)
        if account is None:
            return redirect(request, "login_page")
        tier = form.get("tier", "")
        period_end = form.get("period_end", "")
        price = form.get("price_minor", "")
        if tier not in ("basic", "premium") or any(
            not value.isascii() or not value.isdecimal() or len(value) > 12 for value in (period_end, price)
        ):
            raise HTTPException(400, "Некоректні дані пропозиції", headers=NO_STORE)
        try:
            confirm_demo_renewal(database, account["id"], tier, int(period_end), int(price))
        except QuoteChanged:
            return render(request, database, account["id"], changed=True)
        return redirect(request, "pricing_page")

    return router
