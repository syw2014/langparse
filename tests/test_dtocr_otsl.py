import pytest

from langparse.engines.pdf.deepdoc.rendering import html_table_to_rows
from langparse.engines.pdf.dtocr_otsl import otsl_to_html


def test_otsl_preserves_merged_cells_empty_cells_and_literal_text():
    markup = otsl_to_html("<fcel>A<B>&<lcel><ecel><nl>\n<ucel><xcel><fcel>38<nl>")
    assert "<B>" not in markup
    assert html_table_to_rows(markup) == [["A<B>&", "A<B>&", ""], ["A<B>&", "A<B>&", "38"]]


@pytest.mark.parametrize(
    "text",
    [
        "<fcel>truncated",
        "<fcel>A<nl><ecel><fcel>B<nl>",
        "<fcel>A<lcel><nl><ucel><ecel><nl>",
        "<fcel>A<ecel><nl><ucel><xcel><nl>",
        "<fcel>A<lcel>lost<nl>",
        "<ucel><nl>",
        "comment<fcel>A<nl>",
    ],
)
def test_otsl_rejects_invalid_structure(text):
    with pytest.raises(ValueError):
        otsl_to_html(text)
