from dataclasses import asdict
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.accounts.repository import DEMO_SUBSCRIPTION_SECONDS
from app.database import Connection, Database, Row
from app.history.repository import now_ms, watch_totals
from app.pricing.model import (
    MODEL_VERSION, ONE, REPORT_PARAMETERS, PriceBreakdown, PricingUsage, calculate_price, usage_from_totals,
)


PaidTier = Literal["basic", "premium"]
BASE_PRICES: dict[PaidTier, int] = {"basic": 14900, "premium": 24900}
PERIOD_MS = DEMO_SUBSCRIPTION_SECONDS * 1000


class RenewalQuote(BaseModel):
    tier: PaidTier
    currency: Literal["UAH"] = "UAH"
    base_minor: int
    period_start: int
    period_end: int
    observed_until_ms: int
    model_version: str
    parameters: dict[str, Decimal]
    usage: PricingUsage
    breakdown: PriceBreakdown


class PricingOverview(BaseModel):
    quote: RenewalQuote | None
    reason: Literal["no_active_plan", "next_period_booked"] | None
    recent_renewals: list[RenewalQuote]


class QuoteChanged(Exception):
    """The submitted plan, period, or amount is no longer available."""


def build_quote(
    connection: Connection, account_id: str, tier: PaidTier, period_end: int, timestamp_ms: int,
) -> RenewalQuote:
    period_start = period_end - DEMO_SUBSCRIPTION_SECONDS
    observed_until = min(timestamp_ms + 1, period_end * 1000)
    totals = watch_totals(connection, account_id, period_start * 1000, observed_until)
    previous = connection.execute(
        """
        SELECT coefficient FROM pricing_renewals
        WHERE account_id = $1 AND tier = $2 AND previous_expiry <= $3
        ORDER BY previous_expiry DESC LIMIT 1
        """,
        (account_id, tier, period_start),
    ).fetchone()

    usage = usage_from_totals(
        int(totals["watched_ms"]), int(totals["stalled_ms"]), totals["sessions"],
        int(totals["weighted_bitrate"]), int(totals["premium_ms"]), period_days=PERIOD_MS // 86_400_000,
    )
    base = BASE_PRICES[tier]
    breakdown = calculate_price(base, usage, Decimal(previous["coefficient"]) if previous else ONE)
    return RenewalQuote(
        tier=tier, base_minor=base, period_start=period_start, period_end=period_end,
        observed_until_ms=observed_until, model_version=MODEL_VERSION, parameters=asdict(REPORT_PARAMETERS),
        usage=usage, breakdown=breakdown,
    )


def read_subscription(connection: Connection, account_id: str, *, lock: bool = False) -> Row | None:
    lock_clause = " FOR UPDATE" if lock else ""
    return connection.execute(
        "SELECT tier, expires_at FROM subscriptions WHERE account_id = $1" + lock_clause, (account_id,),
    ).fetchone()


def overview(database: Database, account_id: str) -> PricingOverview:
    timestamp = now_ms()
    with database.session() as connection:
        subscription = read_subscription(connection, account_id)
        rows = connection.execute(
            """
            SELECT quote_snapshot FROM pricing_renewals WHERE account_id = $1
            ORDER BY confirmed_at DESC, previous_expiry DESC, tier LIMIT 10
            """,
            (account_id,),
        ).fetchall()
        recent = [RenewalQuote.model_validate_json(row["quote_snapshot"]) for row in rows]
        if subscription is None or subscription["expires_at"] * 1000 <= timestamp:
            return PricingOverview(quote=None, reason="no_active_plan", recent_renewals=recent)
        if subscription["expires_at"] * 1000 - PERIOD_MS > timestamp:
            return PricingOverview(quote=None, reason="next_period_booked", recent_renewals=recent)
        quote = build_quote(connection, account_id, subscription["tier"], subscription["expires_at"], timestamp)
    return PricingOverview(quote=quote, reason=None, recent_renewals=recent)


def confirm_demo_renewal(
    database: Database, account_id: str, tier: PaidTier, period_end: int, expected_minor: int,
) -> RenewalQuote:
    with database.session() as connection:
        if database.postgres_url is None:
            connection.execute("BEGIN IMMEDIATE")
        subscription = read_subscription(connection, account_id, lock=bool(database.postgres_url))
        existing = connection.execute(
            """
            SELECT quote_snapshot FROM pricing_renewals
            WHERE account_id = $1 AND tier = $2 AND previous_expiry = $3
            """,
            (account_id, tier, period_end),
        ).fetchone()
        if existing is not None:
            saved = RenewalQuote.model_validate_json(existing["quote_snapshot"])
            if saved.breakdown.price_minor == expected_minor:
                return saved
            raise QuoteChanged

        timestamp = now_ms()
        if (subscription is None or subscription["tier"] != tier or subscription["expires_at"] != period_end
                or not period_end * 1000 - PERIOD_MS <= timestamp < period_end * 1000):
            raise QuoteChanged
        quote = build_quote(connection, account_id, tier, period_end, timestamp)
        if quote.breakdown.price_minor != expected_minor:
            raise QuoteChanged
        connection.execute(
            """
            INSERT INTO pricing_renewals (
                account_id, tier, previous_expiry, confirmed_at, coefficient, price_minor, quote_snapshot
            ) VALUES ($1, $2, $3, $4, $5, $6, $7)
            """,
            (account_id, tier, period_end, timestamp // 1000, str(quote.breakdown.coefficient),
             quote.breakdown.price_minor, quote.model_dump_json()),
        )
        connection.execute(
            "UPDATE subscriptions SET expires_at = $1 WHERE account_id = $2",
            (period_end + DEMO_SUBSCRIPTION_SECONDS, account_id),
        )
        return quote
