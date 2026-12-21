import random
import unittest
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from app.accounts.repository import DEMO_SUBSCRIPTION_SECONDS, find_account, register, set_demo_subscription
from app.database import Database
from app.history.repository import save_snapshot
from app.history.schema import WatchSnapshot
from app.migrations import prepare_database
from app.pricing.model import PricingUsage, calculate_price
from app.pricing.service import QuoteChanged, confirm_demo_renewal, overview
from experiments.pricing_cases import NO_ACTIVITY, Observation


def make_usage(**changes):
    values = {
        "watched_ms": 72_000_000, "sessions": 17, "stalled_ms": 0, "watch_hours": Decimal(20),
        "sessions_per_week": Decimal(4), "bitrate_kbps": Decimal(8000), "buffering_fraction": Decimal(0),
        "premium_fraction": Decimal("0.25"),
    }
    return PricingUsage(**(values | changes))


class PricingModelTests(unittest.TestCase):
    def test_seeded_price_properties(self):
        """Repeat the 500 one-factor checks described in the thesis."""
        rng = random.Random(120428)
        for case in range(500):
            minutes = rng.randint(1, 5000)
            obs = Observation(minutes, rng.randint(1, 45), rng.randint(1000, 10000),
                              rng.randint(0, 300), rng.randint(0, minutes))
            previous = Decimal(rng.randint(680, 1300)) / 1000
            usage = obs.to_usage(30)
            with self.subTest(case=case):
                result = calculate_price(24900, usage, previous)
                self.assertGreaterEqual(result.coefficient, max(Decimal("0.68"), previous * Decimal("0.9")))
                self.assertLessEqual(result.coefficient, min(Decimal("1.30"), previous * Decimal("1.1")))
                self.assertEqual(calculate_price(24900, NO_ACTIVITY.to_usage(30), previous).coefficient, previous)
                # Vary hours directly so both the stall and premium fractions stay fixed.
                for higher in (
                    usage.model_copy(update={"watch_hours": usage.watch_hours + 1}),
                    replace(obs, sessions=obs.sessions + 1).to_usage(30),
                    replace(obs, video_bitrate_kbps=obs.video_bitrate_kbps + 500).to_usage(30),
                    replace(obs, premium_minutes=min(minutes, obs.premium_minutes + 15)).to_usage(30),
                ):
                    self.assertGreaterEqual(calculate_price(24900, higher, previous).price_minor, result.price_minor)
                delayed = replace(obs, stall_minutes=obs.stall_minutes + 15).to_usage(30)
                self.assertLessEqual(calculate_price(24900, delayed, previous).price_minor, result.price_minor)

    def test_report_formula_and_currency_rounding(self):
        result = calculate_price(14900, make_usage())
        self.assertAlmostEqual(float(result.engagement), 0.5917723353, places=9)
        self.assertEqual(result.quality, Decimal(1))
        self.assertEqual(result.compensation, Decimal(0))
        self.assertEqual(result.price_minor, 15598)

    def test_compensation_and_step_limits(self):
        clean = calculate_price(14900, make_usage())
        at_threshold = calculate_price(14900, make_usage(buffering_fraction=Decimal("0.02")))
        degraded = calculate_price(14900, make_usage(buffering_fraction=Decimal("0.10")))
        self.assertEqual(at_threshold.compensation, Decimal(0))
        self.assertEqual(degraded.compensation, Decimal("0.15"))
        self.assertLess(degraded.price_minor, clean.price_minor)
        extreme = make_usage(
            watched_ms=1, watch_hours=Decimal("0.0001"), sessions_per_week=Decimal(0),
            bitrate_kbps=Decimal(1), premium_fraction=Decimal(0), buffering_fraction=Decimal("0.50"),
        )
        lowered = calculate_price(14900, extreme, previous=Decimal("1.30"))
        self.assertEqual(lowered.coefficient, Decimal("1.1700"))
        raised = calculate_price(14900, make_usage(), previous=Decimal("0.68"))
        self.assertEqual(raised.coefficient, Decimal("0.7480"))

    def test_missing_data_preserves_previous_coefficient(self):
        usage = make_usage(watched_ms=0, sessions=0, bitrate_kbps=None)
        first = calculate_price(14900, usage)
        later = calculate_price(14900, usage, previous=Decimal("1.125"))
        self.assertEqual(first.price_minor, 14900)
        self.assertIsNone(first.engagement)
        self.assertEqual(later.coefficient, Decimal("1.125"))
        self.assertEqual(later.price_minor, 16763)


class PricingRenewalTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Database(sqlite_path=Path(directory.name) / "pricing.sqlite3")
        prepare_database(self.database, demo_data=True)
        token = register(self.database, "pricing@example.test", "a test password")
        self.account_id = find_account(self.database, token)["id"]
        self.period_start = 1_800_000_000
        self.period_end = self.period_start + DEMO_SUBSCRIPTION_SECONDS

    def test_preview_uses_period_metrics_and_renewal_is_atomic_and_idempotent(self):
        def watch_at(second, slug, watched, stall, tier, bitrate):
            with patch("app.history.repository.now_ms", return_value=second * 1000):
                save_snapshot(self.database, self.account_id, str(uuid4()), WatchSnapshot(
                    video_slug=slug, watched_ms=watched, stalled_ms=stall), tier, bitrate)

        with patch("app.accounts.repository.time.time", return_value=self.period_start):
            set_demo_subscription(self.database, self.account_id, "premium")
        watch_at(self.period_start - 1, "orbyta", 9000, 0, "premium", 377805)
        watch_at(self.period_start + 10, "orbyta", 8000, 2000, "premium", 377805)
        timestamp = (self.period_start + 100) * 1000
        with patch("app.pricing.service.now_ms", return_value=timestamp):
            initial = overview(self.database, self.account_id)
            self.assertEqual(initial.recent_renewals, [])
            self.assertEqual(initial.quote.usage.watched_ms, 8000)
            self.assertEqual(initial.quote.usage.buffering_fraction, Decimal("0.2"))
            self.assertEqual(initial.quote.usage.premium_fraction, Decimal(1))
            price = initial.quote.breakdown.price_minor
            with self.assertRaises(QuoteChanged):
                confirm_demo_renewal(self.database, self.account_id, "premium", self.period_end, price - 1)

            def confirm():
                return confirm_demo_renewal(self.database, self.account_id, "premium", self.period_end, price)

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [pool.submit(confirm), pool.submit(confirm)]
                self.assertEqual([task.result() for task in results], [initial.quote, initial.quote])
            booked = overview(self.database, self.account_id)
            self.assertEqual(booked.reason, "next_period_booked")
            self.assertEqual(booked.recent_renewals, [initial.quote])
            with patch("app.accounts.repository.time.time", return_value=self.period_start + 100):
                set_demo_subscription(self.database, self.account_id, "premium")
            self.assertEqual(overview(self.database, self.account_id).reason, "next_period_booked")

        with patch("app.pricing.service.now_ms", return_value=self.period_end * 1000 + 1):
            next_quote = overview(self.database, self.account_id).quote
        self.assertEqual(next_quote.period_end, self.period_end + DEMO_SUBSCRIPTION_SECONDS)
        self.assertEqual(next_quote.breakdown.previous_coefficient, initial.quote.breakdown.coefficient)
        self.assertEqual(next_quote.breakdown.price_minor, price)
