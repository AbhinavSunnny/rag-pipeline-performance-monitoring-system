"""Unit tests for Step 4 object store, parser adapters, chunking and Celery config."""

from __future__ import annotations

import io

import docx
import pypdf
import pytest

from backend.services.ingestion import PipelineConfig, chunk_text
from backend.services.object_store import LocalFilesystemObjectStore, ObjectStoreError, sha256_hex
from backend.services.parsers import (
    CsvParser,
    DocxParser,
    HtmlParser,
    JsonParser,
    MarkdownParser,
    ParserError,
    PdfParser,
    TextParser,
    resolve_parser,
)
from rag.celery_app import make_celery_app
from rag.config import Settings


def test_local_object_store_roundtrip_contract_and_traversal(tmp_path) -> None:
    store = LocalFilesystemObjectStore(tmp_path / "objects")
    data = b"hello object store"
    key = "tenant/t1/docs/a.txt"
    assert store.put_bytes(key, data) == sha256_hex(data)
    assert store.exists(key)
    assert store.get_bytes(key) == data
    with pytest.raises(ObjectStoreError):
        store.get_bytes("tenant/t1/missing.txt")
    store.delete(key)
    assert not store.exists(key)
    for bad_key in ("../escape.txt", "/abs.txt", "a/../b.txt", "a\\b.txt", ""):
        with pytest.raises(ObjectStoreError):
            store.put_bytes(bad_key, b"x")


def _minimal_docx(paragraphs: list[str]) -> bytes:
    document = docx.Document()
    for index, text in enumerate(paragraphs):
        if index == 0:
            document.add_heading(text, level=1)
        else:
            document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _minimal_pdf(text: str) -> bytes:
    writer = pypdf.PdfWriter()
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


def test_parser_adapters_supported_formats_and_failures() -> None:
    assert "hello" in TextParser().parse(b"hello\r\nworld").text
    assert "Heading" in MarkdownParser().parse(b"# Heading\nbody").text
    html = HtmlParser().parse(
        b"<html><body><h1>Title</h1><script>x()</script><p>Body</p></body></html>"
    )
    assert "Title" in html.text and "Body" in html.text and "x()" not in html.text
    csv_text = CsvParser().parse(b"a,b\n1,2\n").text
    assert "a | b" in csv_text and "1 | 2" in csv_text
    assert '"a": 1' in JsonParser().parse(b'{"a": 1}').text
    docx = DocxParser().parse(_minimal_docx(["Docx hello", "second"]))
    assert "Docx hello" in docx.text and docx.page_count == 1
    pdf = PdfParser().parse(_minimal_pdf("PDF hello world"))
    assert "PDF hello world" in pdf.text and pdf.page_count == 1

    with pytest.raises(ParserError) as exc:
        TextParser().parse(b"\xff\xfe")
    assert exc.value.code == "invalid_encoding"
    with pytest.raises(ParserError) as exc:
        JsonParser().parse(b"{not json")
    assert exc.value.code == "corrupt_document"
    with pytest.raises(ParserError) as exc:
        DocxParser().parse(b"not a zip")
    assert exc.value.code == "corrupt_document"
    with pytest.raises(ParserError) as exc:
        PdfParser().parse(b"not a pdf")
    assert exc.value.code == "corrupt_document"
    with pytest.raises(ParserError) as exc:
        resolve_parser("malware.exe", "application/octet-stream")
    assert exc.value.code == "unsupported_format"
    assert resolve_parser("readme.md").name == "markdown_it"


def test_chunk_text_offsets_overlap_and_headings() -> None:
    text = "# Heading\n" + ("Sentence about reliability. " * 30)
    config = PipelineConfig(chunk_size_chars=120, chunk_overlap_chars=20, embedding_dimensions=8)
    chunks = chunk_text(
        text,
        chunk_size_chars=config.chunk_size_chars,
        chunk_overlap_chars=config.chunk_overlap_chars,
    )
    assert len(chunks) > 1
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    for chunk in chunks:
        assert text[chunk.char_start : chunk.char_end] == chunk.text
        assert chunk.char_end > chunk.char_start
        assert chunk.heading_path == "Heading"
    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert current.char_start < previous.char_end
    assert chunk_text("   ", chunk_size_chars=10, chunk_overlap_chars=0) == []


def test_celery_app_local_queue_configuration() -> None:
    settings = Settings(valkey_url="redis://127.0.0.1:6380/0", ingestion_eager=True)
    app = make_celery_app(settings)
    assert app.conf.broker_url == "redis://127.0.0.1:6380/0"
    assert app.conf.task_default_queue == "ingestion"
    assert app.conf.task_always_eager is True
    assert app.conf.task_acks_late is True
    from backend.services.celery_tasks import process_item_task

    assert process_item_task.name == "rag.ingestion.process_item"
