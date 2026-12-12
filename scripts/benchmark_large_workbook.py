"""串行生成并验证大表。运行 python -m scripts.benchmark_large_workbook。"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter, process_time

import openpyxl
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import PatternFill

HEADERS = ["序号", "商品编码", "数量", "单价", "金额"]
SHEET = "销售明细"


def _values(index: int) -> list:
    return [
        index,
        f"SKU-{index % 1000:04d}",
        index % 10 + 1,
        index % 100 + 1,
        f"=C{index + 1}*D{index + 1}",
    ]


def _generate(path: Path, rows: int) -> None:
    book = openpyxl.Workbook(write_only=True)
    sheet = book.create_sheet(SHEET)
    header = [WriteOnlyCell(sheet, value=name) for name in HEADERS]
    fill = PatternFill("solid", fgColor="336699")
    for cell in header:
        cell.fill = fill
    sheet.append(header)
    for index in range(1, rows + 1):
        values = _values(index)
        amount = WriteOnlyCell(sheet, value=values[-1])
        amount.number_format = "#,##0.00"
        sheet.append([*values[:-1], amount])
    book.save(path)


def _verify(result, rows: int) -> None:
    diagnostics = result.diagnostics
    if (
        diagnostics.status != "success"
        or diagnostics.coverage_ratio != 1
        or diagnostics.source_ref_validity_ratio != 1
        or not diagnostics.reconstruction_passed
    ):
        raise ValueError(f"工作簿诊断未通过 {diagnostics.status}")
    (sheet,) = result.structure.sheets
    (block,) = sheet.blocks
    table = block.logical_table
    if table is None or [column.path for column in table.columns] != [[key] for key in HEADERS]:
        raise ValueError("表头不匹配")
    if len(table.rows) != rows + 1 or table.rows[0].role != "header":
        raise ValueError("业务行数不匹配")
    cells = result.structure.snapshot.sheets[0].cells
    for index in range(1, rows + 1):
        row = table.rows[index]
        number = index + 1
        values = _values(index)
        if (
            row.role != "data"
            or row.values != list(map(str, values))
            or row.source_ref.sheet_name != SHEET
            or row.source_ref.range != f"A{number}:E{number}"
            or row.source_cells != [f"{column}{number}" for column in "ABCDE"]
            or cells[f"E{number}"].formula != values[-1]
            or cells[f"E{number}"].number_format != "#,##0.00"
        ):
            raise ValueError(f"第 {number} 行角色、数据、来源或公式格式不匹配")


def _measure(path: Path, rows: int) -> dict:
    from langparse.parsers.excel_parser import ExcelParser

    parser = ExcelParser()
    start_cpu = process_time()
    start = perf_counter()
    result = parser.parse_result(path)
    elapsed = perf_counter() - start
    cpu = process_time() - start_cpu
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    _verify(result, rows)
    return {
        "rows": rows,
        "input_bytes": path.stat().st_size,
        "parse_result_seconds": round(elapsed, 3),
        "parse_cpu_seconds": round(cpu, 3),
        "process_peak_rss_mib": round(peak / (1024**2 if sys.platform == "darwin" else 1024), 2),
        "verified_data_rows": rows,
        "verified_formulas": rows,
        "verified_row_ranges": rows,
        "verified_data_cell_refs": rows * len(HEADERS),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", nargs="+", type=int, default=[50000, 100000])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if any(not 2 <= count <= 1048575 for count in args.rows):
        parser.error("数据行数范围为 2 至 1048575")
    if args.worker:
        print(json.dumps(_measure(args.worker, args.rows[0])))
        return

    now = datetime.now(timezone.utc)
    output = args.output or Path(f"reports/large-workbook/{now:%Y%m%dT%H%M%SZ}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        parser.error(f"输出文件已存在 {output}")
    report = {
        "started_utc": now.isoformat(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "openpyxl": openpyxl.__version__,
        "synthetic": True,
        "headers": HEADERS,
        "results": [],
    }
    with tempfile.TemporaryDirectory() as folder:
        for count in args.rows:
            path = Path(folder) / f"{count}.xlsx"
            _generate(path, count)
            command = [
                sys.executable,
                "-m",
                "scripts.benchmark_large_workbook",
                "--worker",
                str(path),
                "--rows",
                str(count),
            ]
            measurement = json.loads(subprocess.check_output(command, text=True))
            report["results"].append(measurement)
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(output, measurement, flush=True)


if __name__ == "__main__":
    main()
