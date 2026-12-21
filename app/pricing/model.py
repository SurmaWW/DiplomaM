from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext

from pydantic import BaseModel, ConfigDict


ZERO = Decimal(0)
ONE = Decimal(1)


@dataclass(frozen=True)
class PricingParameters:
    hours_reference: Decimal = Decimal("20")
    sessions_reference: Decimal = Decimal("4")
    bitrate_reference_kbps: Decimal = Decimal("8000")
    weight_hours: Decimal = Decimal("0.35")
    weight_sessions: Decimal = Decimal("0.25")
    weight_quality: Decimal = Decimal("0.15")
    weight_premium: Decimal = Decimal("0.25")
    quality_bitrate_weight: Decimal = Decimal("0.6")
    quality_stall_multiplier: Decimal = Decimal("10")
    coefficient_min: Decimal = Decimal("0.80")
    coefficient_max: Decimal = Decimal("1.30")
    logistic_midpoint: Decimal = Decimal("0.50")
    logistic_steepness: Decimal = Decimal("6")
    stall_threshold: Decimal = Decimal("0.02")
    compensation_slope: Decimal = Decimal("2")
    compensation_max: Decimal = Decimal("0.15")
    previous_weight: Decimal = Decimal("0.60")
    step_limit: Decimal = Decimal("0.10")


REPORT_PARAMETERS = PricingParameters()
MODEL_VERSION = "report-v1"


class PricingUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    watched_ms: int
    sessions: int
    stalled_ms: int
    watch_hours: Decimal
    sessions_per_week: Decimal
    bitrate_kbps: Decimal | None
    buffering_fraction: Decimal
    premium_fraction: Decimal


class PriceBreakdown(BaseModel):
    model_config = ConfigDict(frozen=True)

    engagement: Decimal | None
    quality: Decimal | None
    raw_coefficient: Decimal | None
    compensation: Decimal
    target_coefficient: Decimal | None
    previous_coefficient: Decimal
    smoothed_coefficient: Decimal
    coefficient: Decimal
    price_minor: int


def usage_from_totals(
    watched_ms: int, stalled_ms: int, sessions: int, weighted_bitrate: int,
    premium_ms: int, *, period_days: int,
) -> PricingUsage:
    with localcontext() as decimal_context:
        decimal_context.prec = 32
        return PricingUsage(
            watched_ms=watched_ms, stalled_ms=stalled_ms, sessions=sessions,
            watch_hours=Decimal(watched_ms) / 3_600_000,
            sessions_per_week=Decimal(sessions) * 7 / period_days,
            bitrate_kbps=Decimal(weighted_bitrate) / (1000 * watched_ms) if watched_ms else None,
            buffering_fraction=Decimal(stalled_ms) / (watched_ms + stalled_ms) if watched_ms + stalled_ms else ZERO,
            premium_fraction=Decimal(premium_ms) / watched_ms if watched_ms else ZERO,
        )


def calculate_price(
    base_minor: int, usage: PricingUsage, previous: Decimal = ONE,
    parameters: PricingParameters = REPORT_PARAMETERS,
) -> PriceBreakdown:
    with localcontext() as decimal_context:
        decimal_context.prec = 32
        if usage.watched_ms == 0:
            engagement = quality = raw = target = None
            compensation = ZERO
            smoothed = coefficient = previous
        else:
            p = parameters
            hours = ONE - (-usage.watch_hours / p.hours_reference).exp()
            sessions = ONE - (-usage.sessions_per_week / p.sessions_reference).exp()
            bitrate = min(ONE, (usage.bitrate_kbps or ZERO) / p.bitrate_reference_kbps)
            stall_quality = ONE - min(ONE, p.quality_stall_multiplier * usage.buffering_fraction)
            quality = p.quality_bitrate_weight * bitrate + (ONE - p.quality_bitrate_weight) * stall_quality
            engagement = (p.weight_hours * hours + p.weight_sessions * sessions
                          + p.weight_quality * quality + p.weight_premium * usage.premium_fraction)
            raw = p.coefficient_min + (p.coefficient_max - p.coefficient_min) / (
                ONE + (-p.logistic_steepness * (engagement - p.logistic_midpoint)).exp()
            )
            compensation = min(p.compensation_max, p.compensation_slope * max(ZERO, usage.buffering_fraction - p.stall_threshold))
            target = raw * (ONE - compensation)
            smoothed = p.previous_weight * previous + (ONE - p.previous_weight) * target
            lower = max(p.coefficient_min * (ONE - p.compensation_max), previous * (ONE - p.step_limit))
            upper = min(p.coefficient_max, previous * (ONE + p.step_limit))
            coefficient = min(upper, max(lower, smoothed))

        price_minor = int((Decimal(base_minor) * coefficient).quantize(ONE, rounding=ROUND_HALF_UP))
        return PriceBreakdown(
            engagement=engagement, quality=quality, raw_coefficient=raw, compensation=compensation,
            target_coefficient=target, previous_coefficient=previous, smoothed_coefficient=smoothed,
            coefficient=coefficient, price_minor=price_minor,
        )
