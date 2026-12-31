import csv
from pathlib import Path

from langparse.core.parser import BaseParser
from langparse.parsers.sniff import looks_like_ole_binary, looks_like_zip_ooxml
from langparse.progress import ProgressCallback, ProgressReporter
from langparse.types import ParsedDocumentResult, ParsedElement, ParseDiagnostics, ParsedPageResult
from langparse.workbooks.modeling import (
    RequiredWorkbookDisambiguationError,
    WorkbookDisambiguation,
)


class ExcelParser(BaseParser):
    """
    Parses workbook facts and exposes one compatibility part per sheet.

    Sheets keep stable ordinals but are not pages, so Excel results are always
    marked ``paginated=False``.
    """

    def __init__(
        self,
        disambiguation: str | WorkbookDisambiguation | None = None,
        *,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        if isinstance(disambiguation, WorkbookDisambiguation):
            self.disambiguation = disambiguation
        elif isinstance(disambiguation, str):
            mode = disambiguation.lower()
            if mode == "off":
                self.disambiguation = WorkbookDisambiguation.off()
            elif mode in ("auto", "required"):
                from langparse.workbooks.modeling.openai_adapter import (
                    OpenAIWorkbookStructureAdapter,
                )

                adapter = OpenAIWorkbookStructureAdapter.from_env(
                    cli_model=model,
                    cli_api_key=api_key,
                    cli_base_url=base_url,
                )
                if mode == "auto":
                    self.disambiguation = WorkbookDisambiguation.auto(adapter)
                else:
                    self.disambiguation = WorkbookDisambiguation.required(adapter)
            else:
                raise ValueError(f"Invalid disambiguation mode: {disambiguation}")
        elif model is not None:
            from langparse.workbooks.modeling.openai_adapter import (
                OpenAIWorkbookStructureAdapter,
            )

            adapter = OpenAIWorkbookStructureAdapter.from_env(
                cli_model=model,
                cli_api_key=api_key,
                cli_base_url=base_url,
            )
            self.disambiguation = WorkbookDisambiguation.auto(adapter)
        else:
            self.disambiguation = (
                WorkbookDisambiguation.off() if disambiguation is None else disambiguation
            )

    def parse_result(
        self, file_path: str | Path, *, progress_callback: ProgressCallback | None = None, **kwargs
    ) -> ParsedDocumentResult:
        path = self._resolve_existing_path(file_path)
        reporter = ProgressReporter(path, progress_callback)

        if looks_like_zip_ooxml(path):
            return self._parse_ooxml(path, reporter)

        try:
            import pandas as pd
        except ImportError:
            raise ImportError(
                'pandas is required. Install with `pip install "langparse[excel]"`.'
            ) from None

        # The extension names one of .csv/.xls/.xlsx, but it can lie -- a
        # workbook re-exported or renamed to .csv (or vice versa) would
        # otherwise be handed to the wrong pandas reader. Content decides:
        # a real workbook is either a ZIP-OOXML or legacy-OLE container;
        # anything else is read as delimited text regardless of its label.
        reporter.emit("extracting")
        is_legacy_workbook = looks_like_ole_binary(path)
        if is_legacy_workbook:
            try:
                sheets = pd.read_excel(path, sheet_name=None)
            except ImportError as exc:
                raise ImportError(f'{exc} Install with `pip install "langparse[excel]"`.') from exc
        else:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                sample = stream.read(65536)
            try:
                delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
            except csv.Error:
                # A sample can end inside a quoted multiline field. The header
                # still provides a delimiter without counting commas in prose.
                try:
                    delimiter = (
                        csv.Sniffer().sniff(sample.splitlines()[0], delimiters=",\t;|").delimiter
                    )
                except (csv.Error, IndexError):
                    delimiter = ","
            sheets = {
                None: pd.read_csv(
                    path, sep=delimiter, encoding="utf-8-sig", dtype=str, keep_default_na=False
                )
            }

        reporter.emit("rendering")
        pages = [
            self._page_for_sheet(index + 1, sheet_name, frame)
            for index, (sheet_name, frame) in enumerate(sheets.items())
        ]

        return ParsedDocumentResult(
            source=str(path),
            filename=path.name,
            engine="excel",
            pages=pages,
            markdown_content="\n".join(page.markdown_content for page in pages),
            metadata={"extension": path.suffix, "sheet_count": len(pages)},
            paginated=False,
            diagnostics=(
                ParseDiagnostics(
                    status="partial",
                    reconstruction_passed=False,
                    unsupported_features=[
                        "Legacy OLE workbooks use the pandas compatibility adapter; "
                        "rich workbook facts are not available in Phase 1."
                    ],
                )
                if is_legacy_workbook
                else None
            ),
        )

    def _parse_ooxml(self, path: Path, reporter: ProgressReporter) -> ParsedDocumentResult:
        try:
            from langparse.workbooks.adapters import OOXMLWorkbookAdapter
            from langparse.workbooks.assembly import assemble_baseline, assemble_workbook
            from langparse.workbooks.rendering import compatibility_pages
        except ImportError:
            raise ImportError(
                "openpyxl is required for OOXML workbooks. "
                'Install with `pip install "langparse[excel]"`.'
            ) from None

        reporter.emit("extracting")
        snapshot = OOXMLWorkbookAdapter().snapshot(path)
        reporter.emit("assembling")
        try:
            structure, diagnostics = assemble_workbook(
                snapshot,
                disambiguation=self.disambiguation,
            )
        except RequiredWorkbookDisambiguationError:
            raise
        except Exception as exc:
            structure, diagnostics = assemble_baseline(snapshot)
            diagnostics.status = "partial"
            diagnostics.warnings.append(
                f"Semantic workbook assembly failed; retained raw-grid fallback: {type(exc).__name__}"
            )
        from langparse.workbooks.objects import attach_objects

        attach_objects(snapshot, structure, diagnostics)
        reporter.emit("rendering")
        pages = compatibility_pages(snapshot, structure)
        markdown = "\n\n".join(page.markdown_content for page in pages)
        return ParsedDocumentResult(
            source=str(path),
            filename=path.name,
            engine="excel",
            pages=pages,
            markdown_content=markdown,
            metadata={"extension": path.suffix, "sheet_count": len(snapshot.sheets)},
            paginated=False,
            structure=structure,
            diagnostics=diagnostics,
        )

    def _page_for_sheet(self, page_number: int, sheet_name, frame) -> ParsedPageResult:
        try:
            table_markdown = frame.to_markdown(index=False, disable_numparse=True)
        except ImportError as exc:
            raise ImportError(f'{exc} Install with `pip install "langparse[excel]"`.') from exc
        heading = f"## Sheet: {sheet_name}\n" if sheet_name is not None else ""
        markdown_content = f"{heading}\n{table_markdown}\n" if heading else table_markdown

        rows = [[str(column) for column in frame.columns]]
        rows.extend([[self._cell_text(value) for value in row] for row in frame.values])

        return ParsedPageResult(
            page_number=page_number,
            markdown_content=markdown_content,
            plain_text=table_markdown,
            elements=[ParsedElement(kind="table", text=table_markdown)],
            tables=[{"rows": rows, "sheet_name": sheet_name}],
            metadata={"part_kind": "sheet", "sheet_name": sheet_name, "source_range": None},
        )

    def _cell_text(self, value) -> str:
        """
        Render one cell for the structured table.

        Blank cells arrive as NaN rather than None, and a single blank promotes
        an integer column to float -- so a naive str() yields "nan" and "1.0"
        where the source held an empty cell and 1.
        """
        import pandas as pd

        if value is None or pd.isna(value):
            return ""
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
