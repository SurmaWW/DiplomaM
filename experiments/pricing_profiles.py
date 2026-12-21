"""Reproduce the 320-profile pricing experiment from section 7.5.6."""

import argparse
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from random import Random
from statistics import mean

from app.catalog.schema import TIER_LABELS
from app.pricing.model import REPORT_PARAMETERS
from app.pricing.service import BASE_PRICES, PaidTier
from experiments.pricing_cases import MODEL_LABELS, MODEL_PARAMETERS, Observation, Result, Scenario, run_scenario
from experiments.report_workbook import write_workbook


SEED = 120427
PROFILES_PER_GROUP = 40
PERIODS_PER_PROFILE = 12
WORKBOOK_NAME = "Синтетичні_профілі.xlsx"


@dataclass(frozen=True)
class ProfileGroup:
    watch_minutes: int
    sessions: int
    bitrate_kbps: int
    buffering_fraction: float
    premium_fraction: float
    variable: bool = False
    buffering_shock: bool = False


GROUPS = {
    "Мала активність": ProfileGroup(260, 8, 3200, 0.006, 0.10),
    "Регулярний перегляд": ProfileGroup(1150, 20, 5500, 0.012, 0.28, buffering_shock=True),
    "Інтенсивний перегляд": ProfileGroup(3900, 43, 7800, 0.010, 0.62),
    "Змінна активність": ProfileGroup(1500, 23, 6200, 0.019, 0.34, variable=True, buffering_shock=True),
}


def generate_profile(rng: Random, group: ProfileGroup, plan: PaidTier) -> tuple[Observation, ...]:
    activity = rng.uniform(0.75, 1.25)
    inactivity_probability = 0.17 if group.variable else 0.045
    scale_bounds = (0.35, 1.95) if group.variable else (0.80, 1.25)
    periods = []
    for period in range(1, PERIODS_PER_PROFILE + 1):
        if rng.random() < inactivity_probability:
            periods.append(Observation(0, 0, 0, 0, 0))
            continue
        scale = rng.uniform(*scale_bounds)
        watch = max(1, round(group.watch_minutes * activity * scale))
        sessions = max(1, round(group.sessions * scale * rng.uniform(0.8, 1.2)))
        bitrate = round(group.bitrate_kbps * rng.uniform(0.82, 1.18))
        shock = 0.09 if group.buffering_shock and period in (4, 5) else 0
        stall_ratio = min(0.2, group.buffering_fraction * rng.uniform(0.6, 1.5) + shock)
        stalls = round(watch * stall_ratio / (1 - stall_ratio))
        premium = round(watch * min(1, group.premium_fraction * rng.uniform(0.85, 1.15))) if plan == "premium" else 0
        periods.append(Observation(watch, sessions, bitrate, stalls, premium))
    return tuple(periods)


def summary_for(results: list[Result], base: int, model: str) -> tuple:
    prices = [item.price_minor for item in results]
    max_change = max(abs(item.relative_change()) for item in results)
    if model == "full" and max_change > REPORT_PARAMETERS.step_limit + Decimal("1e-25"):
        raise ValueError(f"Модель перевищила ліміт зміни коефіцієнта: {max_change}")
    return (
        f"{mean(prices) / 100:.2f}", f"{min(prices) / 100:.2f}", f"{max(prices) / 100:.2f}",
        f"{max_change * 100:.2f}", sum(price < base for price in prices), sum(price == base for price in prices),
        sum(price > base for price in prices), sum(not item.observation.watch_minutes for item in results),
    )


def run_experiment() -> dict[str, tuple[tuple[str, ...], list[tuple]]]:
    rng = Random(SEED)
    inputs = []
    prices = []
    summaries = []
    for group_name, group in GROUPS.items():
        for plan, base in BASE_PRICES.items():
            plan_name = TIER_LABELS[plan]
            grouped = {model: [] for model in MODEL_PARAMETERS}
            for profile in range(1, PROFILES_PER_GROUP + 1):
                periods = generate_profile(rng, group, plan)
                scenario = Scenario(group_name, periods)
                for period, obs in enumerate(periods, 1):
                    inputs.append((group_name, plan_name, profile, period, obs.watch_minutes, obs.sessions,
                                   obs.video_bitrate_kbps, obs.stall_minutes, obs.premium_minutes))
                for model, parameters in MODEL_PARAMETERS.items():
                    results = run_scenario(scenario, parameters, base)
                    grouped[model].extend(results)
                    for row in results:
                        prices.append((group_name, plan_name, profile, row.period, MODEL_LABELS[model],
                                       Decimal(row.price_minor) / 100, row.previous_coefficient, row.coefficient,
                                       row.relative_change() * 100))
            for model, results in grouped.items():
                summaries.append((group_name, plan_name, MODEL_LABELS[model], *summary_for(results, base, model)))
    keys = ("Група активності", "План", "Профіль у групі", "Період")
    return {
        "Підсумки": ((
            "Група активності", "План", "Модель", "Середня ціна, грн", "Мінімальна ціна, грн",
            "Максимальна ціна, грн", "Максимальна зміна коефіцієнта, %", "Цін нижче базової",
            "Цін на рівні базової", "Цін вище базової", "Періоди без перегляду",
        ), summaries),
        "Метрики за періодами": ((
            *keys, "Перегляд, хв", "Сеанси", "Бітрейт, кбіт/с", "Буферизація, хв", "Преміум-перегляд, хв",
        ), inputs),
        "Ціни за періодами": ((
            *keys, "Модель", "Ціна, грн", "Попередній коефіцієнт", "Фінальний коефіцієнт",
            "Зміна коефіцієнта, %",
        ), prices),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Сценарний експеримент із 320 синтетичними профілями")
    parser.add_argument("--output-dir", type=Path, required=True)
    output = parser.parse_args().output_dir
    output.mkdir(parents=True, exist_ok=True)
    path = output / WORKBOOK_NAME
    results = run_experiment()
    try:
        write_workbook(path, results,
                       frozen_panes={"Підсумки": "D2", "Метрики за періодами": "E2", "Ціни за періодами": "E2"})
    except PermissionError:
        parser.exit(1, f"Не вдалося записати {path}. Закрий файл у Excel або вибери нову папку.\n")
    profiles = len(GROUPS) * len(BASE_PRICES) * PROFILES_PER_GROUP
    print(f"Профілі: {profiles} | Записи метрик: {len(results['Метрики за періодами'][1])} "
          f"| Розраховані ціни: {len(results['Ціни за періодами'][1])}")
    print(f"Книга Excel: {path.resolve()}")


if __name__ == "__main__":
    main()
