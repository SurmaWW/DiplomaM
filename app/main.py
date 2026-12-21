import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.accounts.routes import api_router as accounts_router, create_web_router as create_accounts_web_router
from app.api.health import router as health_router
from app.catalog.routes import api_router as catalog_router, create_web_router
from app.database import Database
from app.history.routes import api_router as history_router, create_web_router as create_history_web_router
from app.migrations import prepare_database
from app.pricing.routes import api_router as pricing_router, create_web_router as create_pricing_web_router
from app.pricing.scenario_routes import create_web_router as create_pricing_scenario_router
from app.recommendations.routes import router as recommendations_router


WEB_DIR = Path(__file__).resolve().parent / "web"


def env_flag(name: str, default: bool) -> bool:
    value = os.getenv(name, "1" if default else "0")
    if value not in {"0", "1"}:
        raise ValueError(f"{name} must be 0 or 1")
    return value == "1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    database = Database.from_env()
    demo_data = env_flag("VIDEO_PLATFORM_DEMO_DATA", default=not database.postgres_url)
    app.state.demo_plans = env_flag("VIDEO_PLATFORM_DEMO_PLANS", default=demo_data and not database.postgres_url)
    app.state.secure_cookies = env_flag("VIDEO_PLATFORM_SECURE_COOKIES", default=False)
    await run_in_threadpool(prepare_database, database, demo_data)
    app.state.database = database
    yield


templates = Jinja2Templates(directory=WEB_DIR / "templates")
app = FastAPI(title="Відеоплатформа", version="0.7.0", lifespan=lifespan)
app.include_router(health_router, prefix="/api/v1")
app.include_router(catalog_router, prefix="/api/v1")
app.include_router(accounts_router, prefix="/api/v1")
app.include_router(history_router, prefix="/api/v1")
app.include_router(pricing_router, prefix="/api/v1")
app.include_router(recommendations_router, prefix="/api/v1")
app.include_router(create_accounts_web_router(templates))
app.include_router(create_history_web_router(templates))
app.include_router(create_pricing_web_router(templates))
app.include_router(create_pricing_scenario_router(templates))
app.include_router(create_web_router(templates))
app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")


@app.get("/", include_in_schema=False)
async def home() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html", media_type="text/html")

