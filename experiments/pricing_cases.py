from dataclasses import dataclass, replace
from decimal import Decimal, localcontext

from app.pricing.model import ONE, REPORT_PARAMETERS, ZERO, PriceBreakdown, PricingParameters, PricingUsage, calculate_price, usage_from_totals
from app.pricing.service import BASE_PRICES, PERIOD_MS


BASE_MINOR = BASE_PRICES["premium"]
PERIOD_DAYS = PERIOD_MS // 86_400_000
MODEL_LABELS = {
    "fixed": "Фіксована ціна",
    "raw": "Початкова адаптивна модель",
    "full": "Повна адаптивна модель",
}
RAW_PARAMETERS = replace(
    REPORT_PARAMETERS, compensation_slope=ZERO, compensation_max=ZERO, previous_weight=ZERO, step_limit=ONE,
)
MODEL_PARAMETERS = {"fixed": None, "raw": RAW_PARAMETERS, "full": REPORT_PARAMETERS}


def variant(**changes: str) -> PricingParameters:
    return replace(REPORT_PARAMETERS, **{key: Decimal(value) for key, value in changes.items()})


CONFIGURATIONS = {
    "report-v1": REPORT_PARAMETERS,
    "lower-steepness": variant(logistic_steepness="3"),
    "higher-steepness": variant(logistic_steepness="9"),
    "faster-response": variant(previous_weight="0.35"),
    "smoother": variant(previous_weight="0.75", step_limit="0.08"),
    "quality-weighted": variant(weight_hours="0.30", weight_sessions="0.20",
                                weight_quality="0.30", weight_premium="0.20"),
    "equal-weights": variant(weight_hours="0.25", weight_quality="0.25"),
}


@dataclass(frozen=True)
class Observation:
    watch_minutes: int
    sessions: int
    video_bitrate_kbps: int
    stall_minutes: int
    premium_minutes: int

    def to_usage(self, period_days: int) -> PricingUsage:
        watched_ms = self.watch_minutes * 60_000
        return usage_from_totals(
            watched_ms, self.stall_minutes * 60_000, self.sessions,
            watched_ms * self.video_bitrate_kbps * 1000, self.premium_minutes * 60_000,
            period_days=period_days,
        )


@dataclass(frozen=True)
class Scenario:
    name: str
    periods: tuple[Observation, ...]


@dataclass(frozen=True)
class Result:
    period: int
    observation: Observation
    previous_coefficient: Decimal
    coefficient: Decimal
    price_minor: int
    previous_price_minor: int
    breakdown: PriceBreakdown | None

    def relative_change(self) -> Decimal:
        with localcontext() as context:
            context.prec = 40
            return (self.coefficient - self.previous_coefficient) / self.previous_coefficient

    def relative_price_change(self) -> Decimal:
        return Decimal(self.price_minor - self.previous_price_minor) / self.previous_price_minor


def run_scenario(scenario: Scenario, parameters: PricingParameters | None, base_minor: int = BASE_MINOR) -> list[Result]:
    previous = ONE
    previous_price = base_minor
    results = []
    for period, observation in enumerate(scenario.periods, 1):
        breakdown = None
        if parameters is not None:
            usage = observation.to_usage(PERIOD_DAYS)
            breakdown = calculate_price(base_minor, usage, previous, parameters)
        coefficient = breakdown.coefficient if breakdown else ONE
        price = breakdown.price_minor if breakdown else base_minor
        results.append(Result(period, observation, previous, coefficient, price, previous_price, breakdown))
        previous, previous_price = coefficient, price
    return results


NO_ACTIVITY = Observation(0, 0, 0, 0, 0)
LIGHT = Observation(240, 8, 3500, 2, 0)
ACTIVE = Observation(4320, 42, 8000, 10, 3024)
TYPICAL = Observation(1800, 24, 6000, 3, 630)
STALL = Observation(1800, 24, 6000, 80, 630)
SEVERE_STALL = Observation(1800, 24, 6000, 240, 630)

SCENARIOS = {
    "inactive": Scenario("Без переглядів", (NO_ACTIVITY,) * 6),
    "occasional": Scenario("Стабільно низька активність", (LIGHT,) * 6),
    "active": Scenario("Стабільно висока активність", (ACTIVE,) * 6),
    "buffering": Scenario("Погіршення буферизації та відновлення", (TYPICAL, TYPICAL, STALL, SEVERE_STALL, TYPICAL, TYPICAL)),
    "activity_shift": Scenario("Різкі зміни активності", (LIGHT, LIGHT, ACTIVE, ACTIVE, LIGHT, LIGHT)),
    "missing_observations": Scenario("Періоди без переглядів після активності", (TYPICAL, ACTIVE, NO_ACTIVITY, NO_ACTIVITY, LIGHT, LIGHT)),
}
