"""Step 2 approved parser dependency integration tests (TD-14 libraries)."""

from __future__ import annotations

import io

import docx
import pypdf
import pytest

from backend.services.ingestion import PipelineConfig
from backend.services.parsers import (
    DocxParser,
    HtmlParser,
    MarkdownParser,
    ParserError,
    PdfParser,
    resolve_parser,
)
from backend.services.tokenization import TokenizerError, count_tokens
from rag.config import Settings


def _pdf_bytes(pages: list[str]) -> bytes:
    writer = pypdf.PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=300, height=300)
        font = writer._add_object(
            pypdf.generic.DictionaryObject(
                {
                    pypdf.generic.NameObject("/Type"): pypdf.generic.NameObject("/Font"),
                    pypdf.generic.NameObject("/Subtype"): pypdf.generic.NameObject("/Type1"),
                    pypdf.generic.NameObject("/BaseFont"): pypdf.generic.NameObject("/Helvetica"),
                }
            )
        )
        page[pypdf.generic.NameObject("/Resources")] = pypdf.generic.DictionaryObject(
            {
                pypdf.generic.NameObject("/Font"): pypdf.generic.DictionaryObject(
                    {pypdf.generic.NameObject("/F1"): font}
                )
            }
        )
        stream = pypdf.generic.DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 20 Td ({text}) Tj ET".encode())
        page[pypdf.generic.NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_parser_registry_uses_installed_td14_libraries() -> None:
    assert type(resolve_parser("report.pdf")).__name__ == "PdfParser"
    assert resolve_parser("report.pdf").name == "pypdf"
    assert resolve_parser("report.docx").name == "python_docx"
    assert resolve_parser("page.html").name == "trafilatura_lxml"
    assert resolve_parser("notes.md").name == "markdown_it"
    for parser in (PdfParser(), DocxParser(), HtmlParser(), MarkdownParser()):
        assert parser.version and parser.version != "unavailable"


def test_pypdf_extracts_pages_and_rejects_corrupt_encrypted_or_empty_pdfs() -> None:
    parsed = PdfParser().parse(_pdf_bytes(["First page evidence", "Second page evidence"]))
    assert parsed.page_count == 2
    assert "First page evidence" in parsed.text and "Second page evidence" in parsed.text
    assert parsed.parser_name == "pypdf"

    with pytest.raises(ParserError) as exc:
        PdfParser().parse(b"%PDF-1.4 truncated")
    assert exc.value.code == "corrupt_document"

    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=300, height=300)
    writer.encrypt("user-secret")
    encrypted = io.BytesIO()
    writer.write(encrypted)
    with pytest.raises(ParserError) as exc:
        PdfParser().parse(encrypted.getvalue())
    assert exc.value.code == "corrupt_document"

    empty_writer = pypdf.PdfWriter()
    empty_writer.add_blank_page(width=300, height=300)
    empty = io.BytesIO()
    empty_writer.write(empty)
    with pytest.raises(ParserError) as exc:
        PdfParser().parse(empty.getvalue())
    assert exc.value.code == "empty_extraction"


def test_python_docx_extracts_headings_paragraphs_and_tables() -> None:
    document = docx.Document()
    document.add_heading("Reliability", level=2)
    document.add_paragraph("Operational evidence paragraph")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    buffer = io.BytesIO()
    document.save(buffer)
    parsed = DocxParser().parse(buffer.getvalue())
    assert parsed.parser_name == "python_docx"
    assert "## Reliability" in parsed.text
    assert "Operational evidence paragraph" in parsed.text
    assert "Metric | Value" in parsed.text
    assert parsed.page_count == 1
    with pytest.raises(ParserError) as exc:
        DocxParser().parse(b"not a docx package")
    assert exc.value.code == "corrupt_document"


def test_trafilatura_extracts_main_content_and_falls_back_for_fragments() -> None:
    body = "Reliability evidence paragraph with meaningful content. " * 8
    html = (
        "<html><head><title>Guide</title></head><body>"
        "<nav>Menu home about contacts</nav>"
        f"<article><h1>Reliability</h1><p>{body}</p></article>"
        "<script>stealTokens()</script><footer>Copyright footer</footer>"
        "</body></html>"
    ).encode()
    parsed = HtmlParser().parse(html)
    assert parsed.parser_name == "trafilatura_lxml"
    assert "Reliability evidence paragraph" in parsed.text
    assert "stealTokens()" not in parsed.text
    assert "Copyright footer" not in parsed.text
    assert parsed.warnings == []

    fragment = HtmlParser().parse(b"<html><body><h1>Title</h1><p>Body</p></body></html>")
    assert "Title" in fragment.text and "Body" in fragment.text


def test_html_falls_back_to_stdlib_when_trafilatura_returns_no_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.services import parsers

    monkeypatch.setattr(parsers.trafilatura, "extract", lambda *args, **kwargs: None)
    parsed = parsers.HtmlParser().parse(
        b"<html><body><h1>Title</h1><script>x()</script><p>Body</p></body></html>"
    )
    assert "Title" in parsed.text and "Body" in parsed.text and "x()" not in parsed.text
    assert "fallback_stdlib_html" in parsed.warnings


def test_markdown_it_preserves_headings_lists_and_strips_inline_markup() -> None:
    parsed = MarkdownParser().parse(
        b"# Heading\n\nParagraph with **bold**, `code` and [link](https://example.invalid).\n\n"
        b"- item one\n- item two\n\n1. first\n2. second\n"
    )
    assert parsed.parser_name == "markdown_it"
    assert parsed.text.startswith("# Heading")
    assert "bold" in parsed.text and "**bold**" not in parsed.text
    assert "- item one" in parsed.text and "- item two" in parsed.text
    assert "1. first" in parsed.text and "2. second" in parsed.text
    assert MarkdownParser().parse(b"   \n").page_count == 0


def test_token_counting_uses_word_default_and_optional_tiktoken_encoding() -> None:
    assert count_tokens("one two three") == 3
    assert count_tokens("any text", encoder=lambda text: len(text)) == 8
    with pytest.raises(TokenizerError) as exc:
        count_tokens("hello", "not-a-real-tiktoken-encoding")
    assert exc.value.code == "tokenizer_unavailable"
    assert PipelineConfig().tokenizer_encoding is None
    assert Settings().tokenizer_encoding is None
