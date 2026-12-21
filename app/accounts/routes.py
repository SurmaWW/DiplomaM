from datetime import datetime, timezone
from secrets import compare_digest
from typing import Annotated
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.accounts import repository
from app.accounts.repository import Account
from app.accounts.security import new_token, valid_email, valid_token
from app.catalog.schema import TIER_LABELS
from app.dependencies import DatabaseDependency


SESSION_COOKIE = "video_session"
CSRF_COOKIE = "video_csrf"
FORM_MAX_BYTES = 8192
NO_STORE = {"Cache-Control": "no-store"}


def cookie_name(request: Request, name: str) -> str:
    return f"__Host-{name}" if request.app.state.secure_cookies else name


def get_cookie(request: Request, name: str) -> str:
    return request.cookies.get(cookie_name(request, name), "")


def set_cookie(request: Request, response: Response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        cookie_name(request, name), value, max_age=max_age,
        path="/", httponly=True, secure=request.app.state.secure_cookies, samesite="lax",
    )


def clear_cookie(request: Request, response: Response, name: str) -> None:
    response.delete_cookie(
        cookie_name(request, name), path="/", httponly=True,
        secure=request.app.state.secure_cookies, samesite="lax",
    )


def render_form_page(
    templates: Jinja2Templates, request: Request, template: str, context: dict, status: int = 200,
) -> Response:
    csrf = get_cookie(request, CSRF_COOKIE)
    needs_csrf = not valid_token(csrf)
    if needs_csrf:
        csrf = new_token()
    response = templates.TemplateResponse(
        request=request, name=template, context={**context, "csrf_token": csrf},
        status_code=status, headers=NO_STORE,
    )
    if needs_csrf:
        set_cookie(request, response, CSRF_COOKIE, csrf, repository.SESSION_SECONDS)
    return response


def current_account(request: Request, database: DatabaseDependency) -> Account | None:
    return repository.find_account(database, get_cookie(request, SESSION_COOKIE))


CurrentAccount = Annotated[Account | None, Depends(current_account)]


async def verified_form(request: Request) -> dict[str, str]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Потрібні дані вебформи")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > FORM_MAX_BYTES:
            raise HTTPException(413, "Форма завелика")
        body.extend(chunk)
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Запит із зовнішньої сторінки відхилено")
    try:
        fields = parse_qsl(body.decode("utf-8"), keep_blank_values=True, max_num_fields=8, errors="strict")
    except ValueError as error:
        raise HTTPException(400, "Некоректна форма") from error
    form = dict(fields)
    if len(form) != len(fields):
        raise HTTPException(400, "Форма містить повторні поля")
    supplied = form.get("csrf_token", "")
    cookie = get_cookie(request, CSRF_COOKIE)
    if not valid_token(supplied) or not valid_token(cookie) or not compare_digest(supplied, cookie):
        raise HTTPException(403, "Онови сторінку та надішли форму ще раз")
    return form


VerifiedForm = Annotated[dict[str, str], Depends(verified_form)]
api_router = APIRouter(tags=["Обліковий запис"])


@api_router.get("/account", summary="Отримати поточний обліковий запис")
def account_details(response: Response, account: CurrentAccount) -> Account:
    if account is None:
        raise HTTPException(401, "Потрібно увійти", headers=NO_STORE)
    response.headers.update(NO_STORE)
    return account


def create_web_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/account", include_in_schema=False)

    def redirect(request: Request, route: str) -> RedirectResponse:
        return RedirectResponse(request.url_for(route), status_code=303, headers=NO_STORE)

    def auth_page(
        request: Request, register_mode: bool, *, email: str = "", error: str = "", status: int = 200,
    ) -> Response:
        context = {"register_mode": register_mode, "email": email, "error": error}
        return render_form_page(templates, request, "auth.html", context, status)

    def complete_login(request: Request, token: str) -> RedirectResponse:
        response = redirect(request, "profile_page")
        set_cookie(request, response, SESSION_COOKIE, token, repository.SESSION_SECONDS)
        clear_cookie(request, response, CSRF_COOKIE)
        return response

    @router.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, account: CurrentAccount):
        return redirect(request, "profile_page") if account else auth_page(request, False)

    @router.post("/login")
    def login(request: Request, form: VerifiedForm, database: DatabaseDependency, account: CurrentAccount):
        if account:
            return redirect(request, "profile_page")
        email = form.get("email", "").strip().lower()
        password = form.get("password", "")
        token = None
        if valid_email(email) and 1 <= len(password) <= 128:
            token = repository.authenticate(database, email, password)
        if token is None:
            return auth_page(request, False, email=email[:254], error="Неправильна пошта або пароль.", status=401)
        return complete_login(request, token)

    @router.get("/register", response_class=HTMLResponse)
    def register_page(request: Request, account: CurrentAccount):
        return redirect(request, "profile_page") if account else auth_page(request, True)

    @router.post("/register")
    def register_account(request: Request, form: VerifiedForm, database: DatabaseDependency, account: CurrentAccount):
        if account:
            return redirect(request, "profile_page")
        email = form.get("email", "").strip().lower()
        password = form.get("password", "")
        if not valid_email(email) or not 12 <= len(password) <= 128:
            return auth_page(
                request, True, email=email[:254], error="Вкажи дійсну адресу та пароль від 12 до 128 символів.", status=400,
            )
        token = repository.register(database, email, password)
        if token is None:
            return auth_page(request, True, email=email, error="Цю адресу вже зареєстровано. Увійди до свого профілю.", status=409)
        return complete_login(request, token)

    @router.get("", response_class=HTMLResponse)
    def profile_page(request: Request, account: CurrentAccount):
        if account is None:
            return redirect(request, "login_page")
        expiration = account["subscription_expires_at"]
        return render_form_page(templates, request, "profile.html", {
            "account": account,
            "expires_on": datetime.fromtimestamp(expiration, tz=timezone.utc) if expiration is not None else None,
            "demo_plans": request.app.state.demo_plans,
            "tier_labels": TIER_LABELS,
        })

    @router.post("/demo-plan")
    def demo_plan(request: Request, form: VerifiedForm, database: DatabaseDependency, account: CurrentAccount):
        if not request.app.state.demo_plans:
            raise HTTPException(404)
        if account is None:
            return redirect(request, "login_page")
        tier = form.get("tier", "")
        if tier not in ("free", "basic", "premium"):
            raise HTTPException(400, "Невідомий тариф")
        repository.set_demo_subscription(database, account["id"], tier)
        return redirect(request, "profile_page")

    @router.post("/logout", dependencies=[Depends(verified_form)])
    def logout(request: Request, database: DatabaseDependency):
        repository.revoke_session(database, get_cookie(request, SESSION_COOKIE))
        response = redirect(request, "login_page")
        clear_cookie(request, response, SESSION_COOKIE)
        clear_cookie(request, response, CSRF_COOKIE)
        return response

    return router
