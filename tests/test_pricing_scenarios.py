import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook

from app.pricing.scenario_routes import input_error
from experiments.pricing import WORKBOOK_NAME, main
from experiments.pricing_cases import MODEL_PARAMETERS, SCENARIOS, Observation, run_scenario


class PricingScenarioTests(unittest.TestCase):
    def test_runner_uses_selected_base_price(self):
        preset = SCENARIOS["inactive"]
        for parameters in MODEL_PARAMETERS.values():
            self.assertEqual([item.price_minor for item in run_scenario(preset, parameters, 14900)], [14900] * 6)

    def test_input_validation_covers_duration_and_tier_constraints(self):
        self.assertIsNone(input_error(Observation(1800, 24, 6000, 240, 630), "premium"))
        self.assertIsNotNone(input_error(Observation(1800, 24, 6000, 240, 630), "basic"))
        self.assertIsNotNone(input_error(Observation(43200, 50, 6000, 1, 0), "basic"))
        self.assertIsNotNone(input_error(Observation(60, 2, 6000, 0, 61), "premium"))
        self.assertIsNotNone(input_error(Observation(0, 1, 0, 0, 0), "premium"))
        self.assertIsNotNone(input_error(Observation(1, 0, 0, 0, 0), "premium"))

    def test_xlsx_only_exports_separate_typed_cells_without_rewriting_csv(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            csv_file = output / "sensitivity.csv"
            csv_file.write_text("existing export", encoding="utf-8")
            with patch("sys.argv", ["pricing", "--output-dir", directory, "--xlsx-only"]), redirect_stdout(StringIO()):
                main()

            workbook = load_workbook(output / WORKBOOK_NAME)
            self.assertEqual(workbook.sheetnames, ["Періоди", "Підсумки", "Чутливість"])
            periods = workbook["Періоди"]
            self.assertEqual((periods.max_row, periods.max_column), (109, 18))
            self.assertEqual([periods[key].value for key in ("A2", "B2", "C2", "D2", "F2", "P2")],
                             ["Без переглядів", "Фіксована ціна", 1, 0, None, 249])
            self.assertEqual(periods["P2"].data_type, "n")
            self.assertEqual(periods["Q2"].number_format, "0.000000%")
            self.assertEqual(periods.freeze_panes, "D2")
            workbook.close()
            self.assertEqual(csv_file.read_text(encoding="utf-8"), "existing export")
            self.assertEqual({entry.name for entry in output.iterdir()}, {csv_file.name, WORKBOOK_NAME})
