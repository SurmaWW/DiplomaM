from dataclasses import fields, replace
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.catalog.schema import TIER_LABELS
from app.pricing.model import REPORT_PARAMETERS
from app.pricing.routes import decimal_text, money
from app.pricing.service import BASE_PRICES, PaidTier
from experiments.pricing_cases import (
    CONFIGURATIONS, MODEL_LABELS, MODEL_PARAMETERS, PERIOD_DAYS, SCENARIOS, Observation, run_scenario,
)


PERIOD_MINUTES = PERIOD_DAYS * 24 * 60
DEFAULT_SCENARIO = "activity_shift"
MODEL_FIELDS = {
    "beta": ("logistic_steepness", "Крутизна β", 1, 1, 12),
    "previous_percent": ("previous_weight", "Вага попереднього коефіцієнта λ", 100, 0, 99),
    "step_percent": ("step_limit", "Ліміт зміни δ", 100, 1, 30),
    "minimum_percent": ("coefficient_min", "Нижня межа Kₘᵢₙ", 100, 1, 100),
    "maximum_percent": ("coefficient_max", "Верхня межа Kₘₐₓ", 100, 100, 300),
}
WEIGHT_FIELDS = {
    "hours_percent": ("weight_hours", "Час перегляду", 100, 0, 100),
    "sessions_percent": ("weight_sessions", "Кількість сеансів", 100, 0, 100),
    "quality_percent": ("weight_quality", "Якість відтворення", 100, 0, 100),
    "premium_percent": ("weight_premium", "Преміум-перегляд", 100, 0, 100),
}
PARAMETER_FIELDS = MODEL_FIELDS | WEIGHT_FIELDS


def parameter_field(name: str):
    _, _, _, minimum, maximum = PARAMETER_FIELDS[name]
    return Field(default=None, ge=minimum, le=maximum)


class ScenarioQuery(BaseModel):
    scenario: str = Field(default=DEFAULT_SCENARIO, max_length=40)
    plan: PaidTier = "premium"
    period: int = Field(default=3, ge=1, le=6)
    watch_minutes: int | None = Field(default=None, ge=0, le=PERIOD_MINUTES)
    sessions: int | None = Field(default=None, ge=0, le=PERIOD_MINUTES)
    video_bitrate_kbps: int | None = Field(default=None, ge=0, le=50_000)
    stall_minutes: int | None = Field(default=None, ge=0, le=PERIOD_MINUTES)
    premium_minutes: int | None = Field(default=None, ge=0, le=PERIOD_MINUTES)
    comparison: str = Field(default="", max_length=24)
    beta: int | None = parameter_field("beta")
    previous_percent: int | None = parameter_field("previous_percent")
    step_percent: int | None = parameter_field("step_percent")
    minimum_percent: int | None = parameter_field("minimum_percent")
    maximum_percent: int | None = parameter_field("maximum_percent")
    hours_percent: int | None = parameter_field("hours_percent")
    sessions_percent: int | None = parameter_field("sessions_percent")
    quality_percent: int | None = parameter_field("quality_percent")
    premium_percent: int | None = parameter_field("premium_percent")


def input_error(observation: Observation, plan: PaidTier) -> str | None:
    if observation.watch_minutes + observation.stall_minutes > PERIOD_MINUTES:
        return f"Перегляд і буферизація разом мають тривати не більше {PERIOD_MINUTES} хв за період."
    if observation.premium_minutes > observation.watch_minutes:
        return "Час преміум-перегляду має бути в межах загального часу перегляду."
    if plan == "basic" and observation.premium_minutes:
        return "Для базового плану час преміум-перегляду має дорівнювати нулю."
    if not observation.watch_minutes and (observation.sessions or observation.stall_minutes or observation.video_bitrate_kbps):
        return "Для періоду без перегляду вкажи 0 для сеансів, бітрейту й буферизації."
    if observation.watch_minutes and (not observation.sessions or not observation.video_bitrate_kbps):
        return "Для періоду з переглядом вкажи щонайменше один сеанс і додатний бітрейт."
    return None


def create_web_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/scenarios", response_class=HTMLResponse)
    def pricing_scenarios(request: Request, query: Annotated[ScenarioQuery, Query()]):
        preset = SCENARIOS.get(query.scenario)
        if preset is None:
            raise HTTPException(404, "Сценарій не знайдено")
        if query.comparison not in ("", "custom") and query.comparison not in CONFIGURATIONS:
            raise HTTPException(404, "Конфігурацію не знайдено")
        # Previously shared preset URLs fill the same editable fields.
        starting_parameters = CONFIGURATIONS.get(query.comparison, REPORT_PARAMETERS)
        parameter_values = {}
        parameter_changes = []
        parameter_overrides = {}
        for name, (attribute, label, scale, _, _) in PARAMETER_FIELDS.items():
            value = getattr(query, name)
            if value is None:
                value = int(getattr(starting_parameters, attribute) * scale)
            parameter_values[name] = value
            parameter_overrides[attribute] = Decimal(value) / scale
            initial = int(getattr(REPORT_PARAMETERS, attribute) * scale)
            if value != initial:
                parameter_changes.append((label, initial, value, "%" if scale == 100 else ""))
        weight_total = sum(parameter_values[name] for name in WEIGHT_FIELDS)
        weight_error = (
            f"Сума ваг має дорівнювати 100%. Зараз {weight_total}%." if weight_total != 100 else None
        )
        periods = list(preset.periods)
        if query.plan == "basic":
            periods = [replace(item, premium_minutes=0) for item in periods]
        index = query.period - 1
        original_periods = tuple(periods)
        overrides = {field.name: value for field in fields(Observation)
                     if (value := getattr(query, field.name)) is not None}
        edited = replace(periods[index], **overrides)
        error = input_error(edited, query.plan)
        changed = not error and edited != periods[index]
        if changed:
            periods[index] = edited
        scenario = replace(preset, periods=tuple(periods))
        base = BASE_PRICES[query.plan]
        runs = {name: run_scenario(scenario, parameters, base) for name, parameters in MODEL_PARAMETERS.items()}
        labels = MODEL_LABELS.copy()
        if parameter_changes and not weight_error:
            comparison_parameters = replace(REPORT_PARAMETERS, **parameter_overrides)
            runs["comparison"] = run_scenario(scenario, comparison_parameters, base)
            labels["comparison"] = "Власні параметри"
        full = runs["full"][index]
        original_price = full.price_minor
        if changed:
            original = replace(preset, periods=original_periods)
            original_price = run_scenario(original, MODEL_PARAMETERS["full"], base)[index].price_minor
        reset_url = request.url_for("pricing_scenarios").include_query_params(
            scenario=query.scenario, plan=query.plan, period=query.period, **parameter_values,
        )
        return templates.TemplateResponse(
            request=request, name="scenarios.html", status_code=422 if error or weight_error else 200,
            context={
                "query": query, "scenarios": SCENARIOS, "tier_labels": TIER_LABELS, "prices": BASE_PRICES,
                "scenario": scenario, "form": edited, "error": error, "changed": changed,
                "original_price": original_price, "scenario_delta": full.price_minor - original_price,
                "reset_url": reset_url, "base": base, "labels": labels, "runs": runs,
                "model_fields": MODEL_FIELDS, "weight_fields": WEIGHT_FIELDS, "parameter_values": parameter_values,
                "parameter_changes": parameter_changes if "comparison" in runs else (), "weight_error": weight_error,
                "selected": {name: items[index] for name, items in runs.items()},
                "max_change": {name: max(abs(item.relative_change()) for item in items) for name, items in runs.items()},
                "money": money, "decimal_text": decimal_text,
                "minutes_limit": PERIOD_MINUTES, "days": PERIOD_DAYS,
                "chart": {name: [item.price_minor for item in items] for name, items in runs.items()},
            },
        )

    return router
