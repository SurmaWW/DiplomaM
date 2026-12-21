from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def write_workbook(
    path: Path,
    datasets: dict[str, tuple[tuple[str, ...], list[tuple]]],
    *,
    frozen_panes: dict[str, str] | None = None,
) -> None:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, (headers, rows) in datasets.items():
        sheet = workbook.create_sheet(title=title)
        sheet.append(headers)
        for row in rows:
            values = []
            for label, value in zip(headers, row, strict=True):
                if value is not None and label.endswith(", %"):
                    value = Decimal(value) / 100
                elif value is not None and label.endswith(", грн"):
                    value = Decimal(value)
                values.append(value)
            sheet.append(values)

        sheet.freeze_panes = (frozen_panes or {}).get(title, "A2")
        sheet.auto_filter.ref = sheet.dimensions
        sheet.row_dimensions[1].height = 32
        for column, label in enumerate(headers, 1):
            cell = sheet.cell(1, column)
            cell.font = Font(bold=True, color="203549")
            cell.fill = PatternFill("solid", fgColor="E9EFF4")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            width = {"Сценарій": 49, "Група активності": 31, "Модель": 33, "План": 21}
            sheet.column_dimensions[get_column_letter(column)].width = width.get(
                label, max(10, min(len(label) + 3, 24)),
            )
            number_format = None
            if label.endswith(", грн"):
                number_format = "#,##0.00"
            elif label.endswith(", %"):
                number_format = "0.000000%" if label.startswith("Зміна") else "0.0000%"
            elif label.endswith("коефіцієнт") or label in ("Індекс залученості", "Компенсація, частка"):
                number_format = "0.000000"
            if number_format:
                for data_cell, in sheet.iter_rows(min_row=2, min_col=column, max_col=column):
                    data_cell.number_format = number_format

    with TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / path.name
        workbook.save(staged)
        staged.replace(path)
