"""Compare parameter sets on identical synthetic paths for both plans.

Eligibility requires a maximum coefficient step of 0.10, at least 0.18
separation between high and low activity after six periods, and at least
0.03 reduction in the shock period versus identical use without stalls.
Among eligible sets, minimize the mean absolute step during small periodic
fluctuations. Rank on development inputs and verify on an independent seed.
"""

import argparse
import csv
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from random import Random
from statistics import mean

from app.catalog.schema import TIER_LABELS
from app.pricing.model import PricingParameters
from app.pricing.service import BASE_PRICES, PaidTier
from experiments.pricing_cases import CONFIGURATIONS, NO_ACTIVITY, Observation, Result, Scenario, run_scenario
from experiments.report_workbook import write_workbook


MAX_STEP = Decimal("0.10")
MIN_ACTIVITY_GAP = Decimal("0.18")
MIN_SHOCK_GAP = Decimal("0.03")
STEP_TOLERANCE = Decimal("1e-25")
SPLITS = {"development": (5091, 8), "validation": (50621, 24)}
SPLIT_LABELS = {"development": "Для добору", "validation": "Контрольна"}
WORKBOOK_NAME = "Калібрування_тарифікації.xlsx"
SUMMARY_COLUMNS = (
    ("split", "Вибірка"), ("configuration", "Конфігурація моделі"), ("profiles", "Профілі"),
    ("max_step", "Максимальний крок K, %"), ("min_activity_gap", "Мін. різниця K за активністю"),
    ("min_shock_gap", "Мін. зниження K через буферизацію"), ("mean_jitter", "Середній крок при коливаннях, %"),
    ("missing_preserved", "Збережено K без переглядів"), ("eligible", "Виконує критерії"),
)
DETAIL_COLUMNS = (
    ("split", "Вибірка"), ("configuration", "Конфігурація моделі"), ("case", "Профіль"), ("plan", "План"),
    ("max_step", "Максимальний крок K, %"), ("activity_gap", "Різниця K за активністю"),
    ("shock_gap", "Зниження K через буферизацію"), ("jitter", "Середній крок при коливаннях, %"),
    ("missing_preserved", "Збережено K без переглядів"),
)


@dataclass(frozen=True)
class Paths:
    plan: PaidTier
    low: tuple[Observation, ...]
    high: tuple[Observation, ...]
    clean: tuple[Observation, ...]
    shock: tuple[Observation, ...]
    fluctuation: tuple[Observation, ...]
    missing: tuple[Observation, ...]


def fraction_minutes(minutes: int, percent: int, plan: PaidTier) -> int:
    return minutes * percent // 100 if plan == "premium" else 0


def make_paths(rng: Random, plan: PaidTier) -> Paths:
    low_time = rng.randint(240, 450)
    high_time = rng.randint(3240, 4500)
    regular_time = rng.randint(1000, 2400)
    low = Observation(low_time, rng.randint(6, 12), rng.randint(3500, 5000), rng.randint(0, 12),
                      fraction_minutes(low_time, rng.randint(0, 10), plan))
    high = Observation(high_time, rng.randint(35, 45), rng.randint(6000, 8000), rng.randint(0, 25),
                       fraction_minutes(high_time, rng.randint(40, 65), plan))
    premium_share = rng.randint(20, 40)
    regular = Observation(regular_time, rng.randint(18, 30), rng.randint(5000, 7500), 0,
                          fraction_minutes(regular_time, premium_share, plan))
    shock = replace(regular, stall_minutes=regular_time * rng.randint(12, 16) // 100)
    time_change = regular_time * rng.randint(10, 20) // 100
    session_change = rng.randint(3, 5)
    bitrate_change = rng.randint(200, 500)
    low_fluctuation = replace(
        regular, watch_minutes=regular_time - time_change, sessions=regular.sessions - session_change,
        video_bitrate_kbps=regular.video_bitrate_kbps - bitrate_change,
        premium_minutes=fraction_minutes(regular_time - time_change, premium_share, plan),
    )
    high_fluctuation = replace(
        regular, watch_minutes=regular_time + time_change, sessions=regular.sessions + session_change,
        video_bitrate_kbps=regular.video_bitrate_kbps + bitrate_change,
        premium_minutes=fraction_minutes(regular_time + time_change, premium_share, plan),
    )
    return Paths(
        plan, (low,) * 6, (high,) * 6, (regular,) * 6,
        (regular,) * 3 + (shock,) + (regular,) * 2,
        (regular,) * 3 + (low_fluctuation, high_fluctuation) * 4,
        (regular, high, NO_ACTIVITY, NO_ACTIVITY, low, low),
    )


@dataclass(frozen=True)
class Metric:
    case: int
    plan: PaidTier
    max_step: Decimal
    activity_gap: Decimal
    shock_gap: Decimal
    jitter: Decimal
    missing_preserved: bool


def evaluate(paths: Paths, parameters: PricingParameters, case: int) -> Metric:
    def run(name: str, observations: tuple[Observation, ...]) -> list[Result]:
        return run_scenario(Scenario(name, observations), parameters, BASE_PRICES[paths.plan])

    low = run("low", paths.low)
    high = run("high", paths.high)
    clean = run("clean", paths.clean)
    shock = run("shock", paths.shock)
    fluctuation = run("fluctuation", paths.fluctuation)
    missing = run("missing", paths.missing)
    max_step = max(abs(row.relative_change()) for series in (low, high, clean, shock, fluctuation, missing) for row in series)
    return Metric(
        case, paths.plan, max_step, high[-1].coefficient - low[-1].coefficient,
        clean[3].coefficient - shock[3].coefficient,
        mean(abs(row.relative_change()) for row in fluctuation[3:]),
        missing[1].coefficient == missing[2].coefficient == missing[3].coefficient,
    )


def summary_for(results: list[Metric]) -> dict[str, int | Decimal | bool]:
    step = max(row.max_step for row in results)
    activity = min(row.activity_gap for row in results)
    shock = min(row.shock_gap for row in results)
    missing = all(row.missing_preserved for row in results)
    return {
        "profiles": len(results), "max_step": step, "min_activity_gap": activity, "min_shock_gap": shock,
        "mean_jitter": mean(row.jitter for row in results), "missing_preserved": missing,
        "eligible": (step <= MAX_STEP + STEP_TOLERANCE and activity >= MIN_ACTIVITY_GAP
                     and shock >= MIN_SHOCK_GAP and missing),
    }


def compare() -> tuple[list[dict], list[dict], str | None]:
    summaries = []
    details = []
    for split, (seed, size) in SPLITS.items():
        rng = Random(seed)
        paths = [make_paths(rng, plan) for _ in range(size) for plan in BASE_PRICES]
        for name, parameters in CONFIGURATIONS.items():
            metrics = [evaluate(path, parameters, case) for case, path in enumerate(paths, 1)]
            summaries.append({"split": split, "configuration": name, **summary_for(metrics)})
            details.extend({"split": split, "configuration": name, **vars(metric)} for metric in metrics)
    eligible = [row for row in summaries if row["split"] == "development" and row["eligible"]]
    winner = min(eligible, key=lambda row: (row["mean_jitter"], row["configuration"])) if eligible else None
    return summaries, details, winner["configuration"] if winner else None


def write_rows(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def workbook_rows(
    rows: list[dict], columns: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, ...], list[tuple]]:
    headers = tuple(label for _, label in columns)
    values = []
    for row in rows:
        cells = []
        for key, label in columns:
            value = row[key]
            if key == "split":
                value = SPLIT_LABELS[value]
            elif key == "plan":
                value = TIER_LABELS[value]
            elif isinstance(value, bool):
                value = "Так" if value else "Ні"
            elif label.endswith(", %"):
                value *= 100
            cells.append(value)
        values.append(tuple(cells))
    return headers, values


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--xlsx-only", action="store_true", help="Зберегти книгу Excel без супровідних CSV")
    args = parser.parse_args()
    summaries, details, winner = compare()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / WORKBOOK_NAME
    try:
        write_workbook(path, {
            "Конфігурації": workbook_rows(summaries, SUMMARY_COLUMNS),
            "Профілі": workbook_rows(details, DETAIL_COLUMNS),
        }, frozen_panes={"Профілі": "D2"})
        if not args.xlsx_only:
            write_rows(args.output_dir / "parameter-comparison.csv", summaries)
            write_rows(args.output_dir / "parameter-comparison-details.csv", details)
    except PermissionError as error:
        target = error.filename2 or error.filename or path
        parser.exit(1, f"Не вдалося записати {target}. Закрий відкритий файл або вибери нову папку.\n")
    validated = any(row["split"] == "validation" and row["configuration"] == winner and row["eligible"]
                    for row in summaries)
    print(f"Candidate: {winner}. Validation eligibility: {validated}.")
    print(f"Книга Excel: {path.resolve()}")


if __name__ == "__main__":
    main()
