import argparse
import csv
import json
from collections.abc import Iterable
from dataclasses import asdict, replace
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from app.pricing.model import MODEL_VERSION, ONE, REPORT_PARAMETERS
from experiments.pricing_cases import BASE_MINOR, MODEL_LABELS, MODEL_PARAMETERS, PERIOD_DAYS, SCENARIOS, Result, run_scenario
from experiments.report_workbook import write_workbook


def uah(minor: int | Decimal) -> str:
    return str((Decimal(minor) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def summary_values(results: list[Result]) -> tuple[str, str, str, str, str, int]:
    prices = [item.price_minor for item in results]
    coefficient_step = max(abs(item.relative_change()) for item in results)
    price_step = max(abs(item.relative_price_change()) for item in results)
    limited = sum(item.breakdown is not None and item.coefficient != item.breakdown.smoothed_coefficient for item in results)
    return (uah(min(prices)), uah(max(prices)), uah(Decimal(sum(prices)) / len(prices)),
            f"{coefficient_step * 100:.4f}", f"{price_step * 100:.4f}", limited)


def write_csv(path: Path, header: tuple[str, ...], rows: Iterable[tuple]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


EXPORT_SHEETS = {"periods": "Періоди", "summary": "Підсумки", "sensitivity": "Чутливість"}
WORKBOOK_NAME = "Результати_сценаріїв.xlsx"


SUMMARY_MEASURES = (
    "Мінімальна ціна, грн", "Максимальна ціна, грн", "Середня ціна, грн",
    "Максимальна зміна коефіцієнта, %", "Максимальна зміна ціни, %", "Періоди з обмеженням коефіцієнта",
)
PERIOD_HEADERS = (
    "Сценарій", "Модель", "Період", "Перегляд, хв", "Сеанси", "Бітрейт, кбіт/с", "Буферизація, хв",
    "Преміум-перегляд, хв", "Попередній коефіцієнт", "Індекс залученості", "Компенсація, частка",
    "Початковий коефіцієнт", "Цільовий коефіцієнт", "Згладжений коефіцієнт", "Фінальний коефіцієнт",
    "Ціна, грн", "Зміна коефіцієнта, %", "Зміна ціни, %",
)


def detail_rows(runs: dict[str, dict[str, list[Result]]]) -> Iterable[tuple]:
    for scenario_id, models in runs.items():
        for model, results in models.items():
            for result in results:
                observation = result.observation
                breakdown = result.breakdown
                yield (
                    SCENARIOS[scenario_id].name, MODEL_LABELS[model], result.period,
                    observation.watch_minutes, observation.sessions, observation.video_bitrate_kbps or None,
                    observation.stall_minutes, observation.premium_minutes,
                    result.previous_coefficient, breakdown.engagement if breakdown else None,
                    breakdown.compensation if breakdown else None,
                    breakdown.raw_coefficient if breakdown else None,
                    breakdown.target_coefficient if breakdown else None,
                    breakdown.smoothed_coefficient if breakdown else None, result.coefficient,
                    uah(result.price_minor), f"{result.relative_change() * 100:.6f}",
                    f"{result.relative_price_change() * 100:.6f}",
                )


def sensitivity_rows() -> Iterable[tuple]:
    for scenario_id in ("buffering", "activity_shift"):
        for steepness in (Decimal(3), REPORT_PARAMETERS.logistic_steepness, Decimal(9)):
            parameters = replace(REPORT_PARAMETERS, logistic_steepness=steepness)
            results = run_scenario(SCENARIOS[scenario_id], parameters)
            yield (SCENARIOS[scenario_id].name, steepness, *summary_values(results))


def save_chart(output: Path, runs: dict[str, dict[str, list[Result]]]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    styles = {"fixed": ("#667085", "--", ""), "raw": ("#A04922", "-.", "s"), "full": ("#14566C", "-", "o")}
    figure, axes = plt.subplots(1, 2, figsize=(10.5, 4.4), sharey=True)
    figure.subplots_adjust(left=0.075, right=0.985, top=0.76, bottom=0.25, wspace=0.15)
    figure.suptitle("Ціна продовження за шість розрахункових періодів", fontsize=14, fontweight="bold", y=0.96)
    figure.text(0.5, 0.875, "Змодельовані перегляди · базова ціна преміум-плану 249 грн", ha="center", fontsize=10)
    for axis, scenario_id in zip(axes, ("activity_shift", "buffering"), strict=True):
        for model, results in runs[scenario_id].items():
            color, line, marker = styles[model]
            axis.plot([row.period for row in results], [row.price_minor / 100 for row in results],
                      label=MODEL_LABELS[model], color=color, linestyle=line, marker=marker, linewidth=1.8)
        axis.set_title(SCENARIOS[scenario_id].name, fontsize=11, loc="left", pad=9)
        axis.set_xlabel("Розрахунковий період")
        axis.set_xticks(range(1, len(SCENARIOS[scenario_id].periods) + 1))
        axis.grid(axis="y", color="#E6EBEF")
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Ціна, грн")
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.5, 0.035), ncol=3, frameon=False)
    figure.savefig(output, dpi=240)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description="Порівняння трьох моделей ціни підписки на змодельованих даних")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--xlsx-only", action="store_true", help="Зберегти книгу Excel без супровідних CSV і JSON")
    parser.add_argument("--plot", action="store_true", help="Додати PNG-графік за допомогою matplotlib")
    options = parser.parse_args()
    output = options.output_dir
    output.mkdir(parents=True, exist_ok=True)

    runs = {scenario_id: {name: run_scenario(scenario, p) for name, p in MODEL_PARAMETERS.items()}
            for scenario_id, scenario in SCENARIOS.items()}
    summary = [
        (SCENARIOS[scenario_id].name, MODEL_LABELS[model], *summary_values(results))
        for scenario_id, models in runs.items() for model, results in models.items()
    ]
    datasets = {
        "periods": (PERIOD_HEADERS, list(detail_rows(runs))),
        "summary": (("Сценарій", "Модель", *SUMMARY_MEASURES), summary),
        "sensitivity": (("Сценарій", "Крутизна β", *SUMMARY_MEASURES), list(sensitivity_rows())),
    }
    workbook_path = output / WORKBOOK_NAME
    try:
        write_workbook(workbook_path, {title: datasets[key] for key, title in EXPORT_SHEETS.items()},
                       frozen_panes={"Періоди": "D2"})
        if not options.xlsx_only:
            for name, (headers, rows) in datasets.items():
                write_csv(output / f"{name}.csv", headers, rows)
            save_manifest(output / "manifest.json")
        if options.plot:
            save_chart(output / "pricing-comparison.png", runs)
    except PermissionError as error:
        target = error.filename2 or error.filename or output
        parser.exit(1, f"Не вдалося записати {target}. Закрий відкритий файл або вибери нову папку.\n")
    print(f"Книга Excel: {workbook_path.resolve()}")


def save_manifest(path: Path) -> None:
    manifest = {
        "data_source": "Синтетичні спостереження, задані в experiments/pricing_cases.py",
        "model_version": MODEL_VERSION, "tier": "premium", "currency": "UAH", "base_price_minor": BASE_MINOR,
        "period_days": PERIOD_DAYS, "initial_coefficient": ONE,
        "step_reference": "Попередня ціна або коефіцієнт. Для першого періоду використано базову ціну й коефіцієнт 1.",
        "no_activity": "Адаптивні моделі зберігають попередній коефіцієнт, фіксована модель зберігає базову ціну.",
        "models": {name: {"label": MODEL_LABELS[name], "parameters": asdict(p) if p else None}
                   for name, p in MODEL_PARAMETERS.items()},
        "scenarios": {scenario_id: asdict(scenario) for scenario_id, scenario in SCENARIOS.items()},
    }
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
