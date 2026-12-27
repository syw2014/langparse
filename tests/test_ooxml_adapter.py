from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.table import Table

from langparse.workbooks.adapters import OOXMLWorkbookAdapter


def test_ooxml_adapter_preserves_workbook_facts(tmp_path):
    path = tmp_path / "facts.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet["A1"] = "Amount"
    sheet["A1"].font = Font(bold=True)
    sheet["A1"].fill = PatternFill("solid", fgColor="FFFF00")
    sheet["A1"].comment = Comment("Source value", "LangParse")
    sheet["A1"].hyperlink = "https://example.com/source"
    sheet["A2"] = 2
    sheet["B2"] = "=A2*2"
    sheet.merge_cells("A3:B3")
    sheet["A3"] = "Merged"
    sheet.row_dimensions[4].hidden = True
    sheet.row_dimensions[2].height = 24
    sheet.column_dimensions["C"].hidden = True
    sheet.column_dimensions["A"].width = 18
    sheet.print_area = "A1:B3"
    hidden = workbook.create_sheet("Hidden")
    hidden.sheet_state = "hidden"
    chart = BarChart()
    chart.add_data(
        Reference(sheet, min_col=1, min_row=1, max_row=2),
        titles_from_data=True,
    )
    sheet.add_chart(chart, "D2")
    workbook.save(path)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)
    data = snapshot.sheets[0]

    assert data.used_range == "A1:B3"
    assert data.cells["B2"].raw_value == "=A2*2"
    assert data.cells["B2"].formula == "=A2*2"
    assert data.cells["A1"].style_id
    assert data.cells["A1"].comment == "Source value"
    assert data.cells["A1"].hyperlink == "https://example.com/source"
    assert data.cells["A3"].rowspan == 1
    assert data.cells["A3"].colspan == 2
    assert data.cells["B3"].merge_anchor == "A3"
    assert data.merged_ranges == ["A3:B3"]
    assert data.row_heights[2] == 24
    assert data.column_widths["A"] == 18
    assert 4 in data.hidden_rows
    assert "C" in data.hidden_columns
    assert data.print_area == ["Data!$A$1:$B$3"]
    assert snapshot.sheets[1].visibility == "hidden"
    assert any(item["kind"] == "chart" and item["anchor"] == "D2" for item in data.objects)


def test_ooxml_adapter_captures_native_region_anchors(tmp_path):
    path = tmp_path / "anchors.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet.append(["Name", "Value", None, "Input", "Rate"])
    sheet.append(["Alpha", 1, None, "Base", 2])
    sheet.add_table(Table(displayName="SalesTable", ref="A1:B2"))
    workbook.defined_names.add(DefinedName("InputBlock", attr_text="'Data'!$D$1:$E$2"))
    workbook.save(path)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)

    assert [
        (anchor.kind, anchor.source_ref.range, anchor.name)
        for anchor in snapshot.sheets[0].region_anchors
    ] == [
        ("excel_table", "A1:B2", "SalesTable"),
        ("defined_name", "D1:E2", "InputBlock"),
    ]


def test_repeated_styles_are_reused_only_within_their_workbook(tmp_path, monkeypatch):
    from langparse.workbooks import adapters

    original = adapters._style_fingerprint
    calls = []

    def record(cell, *, visual_only=False):
        calls.append(visual_only)
        return original(cell, visual_only=visual_only)

    monkeypatch.setattr(adapters, "_style_fingerprint", record)
    adapter = OOXMLWorkbookAdapter()
    fingerprints = []
    for color in ("FF0000", "00FF00"):
        path = tmp_path / f"{color}.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        for row in range(1, 11):
            sheet.cell(row, 1, row).fill = PatternFill("solid", fgColor=color)
        workbook.save(path)
        cells = adapter.snapshot(path).sheets[0].cells
        styles = {(cell.style_id, cell.visual_style_id) for cell in cells.values()}
        assert len(styles) == 1
        fingerprints.append(styles.pop())

    assert calls.count(True) == calls.count(False) == 2
    assert fingerprints[0][0] != fingerprints[1][0]
    assert fingerprints[0][1] != fingerprints[1][1]


def test_visual_style_fingerprint_ignores_number_format_only_changes(tmp_path):
    path = tmp_path / "number-formats.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = 1
    sheet["A1"].number_format = "0"
    sheet["B1"] = 1
    sheet["B1"].number_format = "0.00"
    workbook.save(path)

    data = OOXMLWorkbookAdapter().snapshot(path).sheets[0]

    assert data.cells["A1"].style_id != data.cells["B1"].style_id
    assert data.cells["A1"].visual_style_id == data.cells["B1"].visual_style_id


def test_visual_style_fingerprint_treats_default_and_number_format_only_as_equal(
    tmp_path,
):
    path = tmp_path / "default-and-number-format.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = 1
    sheet["B1"] = 1
    sheet["B1"].number_format = "0.00"
    workbook.save(path)

    data = OOXMLWorkbookAdapter().snapshot(path).sheets[0]

    assert data.cells["A1"].style_id != data.cells["B1"].style_id
    assert data.cells["A1"].visual_style_id == data.cells["B1"].visual_style_id


def test_whole_column_defined_name_is_not_used_as_a_region_anchor(tmp_path):
    path = tmp_path / "whole-column-name.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet.append(["Name", "Value"])
    sheet.append(["Alpha", 1])
    workbook.defined_names.add(DefinedName("AllNames", attr_text="'Data'!$A:$A"))
    workbook.save(path)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)

    assert snapshot.sheets[0].region_anchors == []
    assert snapshot.metadata["warnings"] == ["defined_name_anchor_unsupported"]


def test_sheet_local_defined_name_is_captured_as_a_region_anchor(tmp_path):
    path = tmp_path / "sheet-local-name.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet.append(["Name", "Value"])
    sheet.append(["Alpha", 1])
    sheet.defined_names.add(DefinedName("LocalBlock", attr_text="'Data'!$A$1:$B$2"))
    workbook.save(path)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)

    assert [
        (anchor.kind, anchor.source_ref.key, anchor.name)
        for anchor in snapshot.sheets[0].region_anchors
    ] == [("defined_name", "Data!A1:B2", "LocalBlock")]


def test_excel_table_extent_expands_snapshot_used_range(tmp_path):
    path = tmp_path / "table-with-empty-tail.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet.append(["Name", "Value"])
    sheet.append(["Alpha", 1])
    sheet.add_table(Table(displayName="ReservedRows", ref="A1:B4"))
    workbook.save(path)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)

    assert snapshot.sheets[0].used_range == "A1:B4"


def test_sheet_local_defined_name_shadows_same_named_workbook_definition(tmp_path):
    path = tmp_path / "shadowed-name.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    for row in (["A", "B", "C", "D"], [1, 2, 3, 4]):
        sheet.append(row)
    workbook.defined_names.add(DefinedName("Block", attr_text="'Data'!$A$1:$C$2"))
    sheet.defined_names.add(DefinedName("Block", attr_text="'Data'!$A$1:$B$2"))
    workbook.save(path)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)

    assert [
        (anchor.name, anchor.source_ref.range, anchor.scope)
        for anchor in snapshot.sheets[0].region_anchors
    ] == [("Block", "A1:B2", "worksheet")]


def test_unusable_sheet_local_defined_name_still_shadows_workbook_definition(tmp_path):
    path = tmp_path / "invalid-local-shadow.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet.append(["Name", "Value"])
    sheet.append(["Alpha", 1])
    workbook.defined_names.add(DefinedName("Block", attr_text="'Data'!$A$1:$B$2"))
    sheet.defined_names.add(DefinedName("Block", attr_text="'Data'!$A:$A"))
    workbook.save(path)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)

    assert snapshot.sheets[0].region_anchors == []
    assert snapshot.metadata["warnings"] == ["defined_name_anchor_unsupported"]


def test_sparse_formula_cache_keeps_zero_boolean_and_missing_values(tmp_path):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    source, path = tmp_path / "source.xlsx", tmp_path / "cached.xlsx"
    book = Workbook()
    sheet = book.active
    sheet["C3"] = "=1-1"
    sheet["E3"] = "=1>2"
    sheet["D10"] = "=3+4"
    sheet["C14"] = "=1+2"
    book.save(source)

    # openpyxl writes empty caches. Simulate a producer with stale dimension
    # metadata and only some cached results, including falsey values.
    with ZipFile(source) as original, ZipFile(path, "w") as modified:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                xml = ET.fromstring(data)
                xml.find("{*}dimension").set("ref", "A1:A1")
                cells = {cell.get("r"): cell for cell in xml.iterfind(".//{*}c")}
                cells["E3"].set("t", "b")
                for address, value in (("C3", "0"), ("E3", "0"), ("D10", "7")):
                    cells[address].find("{*}v").text = value
                data = ET.tostring(xml)
            modified.writestr(name, data)

    result = OOXMLWorkbookAdapter().snapshot(path).sheets[0]
    assert result.used_range == "C3:E14"
    assert list(result.cells) == ["C3", "E3", "D10", "C14"]
    assert result.cells["C3"].display_value == "0"
    assert result.cells["E3"].cached_value is False
    assert result.cells["D10"].cached_value == 7
    assert result.cells["C14"].cached_value is None
    assert result.cells["C14"].display_value == "=1+2"


def test_typed_formula_caches_match_standard_reader_with_implicit_coordinates(tmp_path):
    from datetime import datetime
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from openpyxl import load_workbook
    from openpyxl.utils.datetime import MAC_EPOCH

    source, path = tmp_path / "before.xlsx", tmp_path / "typed.xlsx"
    book = Workbook()
    book.epoch = MAC_EPOCH
    sheet = book.active
    sheet["A2"] = "label"
    sheet["B2"] = "=1+1"
    sheet["C2"] = "=2+1"
    sheet["C2"].number_format = "yyyy-mm-dd"
    sheet["A5"] = '="ready"'
    sheet["B5"] = "=1/0"
    book.save(source)
    with ZipFile(source) as original, ZipFile(path, "w") as modified:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                xml = ET.fromstring(data)
                cells = {cell.get("r"): cell for cell in xml.iterfind(".//{*}c")}
                del cells["B2"].attrib["r"]
                cells["B2"].find("{*}v").text = "2"
                cells["C2"].find("{*}v").text = "3"
                cells["A5"].set("t", "str")
                cells["A5"].find("{*}v").text = "ready"
                cells["B5"].set("t", "e")
                cells["B5"].find("{*}v").text = "#DIV/0!"
                data = ET.tostring(xml)
            modified.writestr(name, data)

    snapshot = OOXMLWorkbookAdapter().snapshot(path)
    actual = snapshot.sheets[0].cells
    normal = load_workbook(path, data_only=True)
    for coordinate, cell in actual.items():
        assert cell.cached_value == normal.active[coordinate].value
    assert actual["B2"].formula == "=1+1"
    assert actual["C2"].cached_value == datetime(1904, 1, 4)
    assert actual["A5"].display_value == "ready"
    assert actual["B5"].display_value == "#DIV/0!"
    normal.close()


def test_dimensionless_sheets_only_reread_for_formula_caches(tmp_path, monkeypatch):
    from collections import Counter
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    source, path = tmp_path / "source.xlsx", tmp_path / "cached.xlsx"
    book = Workbook(write_only=True)
    book.create_sheet("输入").append([7])
    book.create_sheet("结果").append(["='输入'!A1"])
    book.save(source)
    with ZipFile(source) as original, ZipFile(path, "w") as modified:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet2.xml":
                xml = ET.fromstring(data)
                xml.find(".//{*}v").text = "7"
                data = ET.tostring(xml)
            modified.writestr(name, data)

    reads = Counter()
    original_open = ZipFile.open

    def count_reads(self, name, *args, **kwargs):
        reads[name] += 1
        return original_open(self, name, *args, **kwargs)

    monkeypatch.setattr(ZipFile, "open", count_reads)
    first, second = OOXMLWorkbookAdapter().snapshot(path).sheets
    assert first.cells["A1"].raw_value == 7
    assert second.cells["A1"].cached_value == 7
    assert reads["xl/worksheets/sheet1.xml"] == 1
    assert reads["xl/worksheets/sheet2.xml"] == 2

    monkeypatch.setattr("langparse.workbooks.adapters._formula_cache_rows", lambda _: None)
    fallback = OOXMLWorkbookAdapter().snapshot(path).sheets[1].cells["A1"]
    assert fallback.cached_value == 7
    assert fallback.formula == "='输入'!A1"
