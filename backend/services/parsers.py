"""Parser registry backed by the approved TD-14 parser libraries.

Formats: TXT, MD, HTML, CSV, JSON, DOCX and PDF. PDF extraction uses pypdf,
DOCX uses python-docx, HTML uses trafilatura + lxml main-content extraction
(with a deterministic stdlib fallback for fragments that yield no main
content), and Markdown uses markdown-it-py. Every adapter keeps the same
DocumentParser registry contract so callers and quarantine behaviour are
unchanged; TXT/CSV/JSON remain stdlib adapters because TD-14 names no library
for them.
"""

from __future__ import annotations

import csv
import importlib.metadata
import io
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Protocol

import docx
import pypdf
import trafilatura
from docx.oxml.ns import qn
from markdown_it import MarkdownIt


class ParserError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class ParsedDocument:
    text: str
    page_count: int
    char_count: int = field(init=False, default=0)
    parser_name: str
    parser_version: str = "1.0"
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.char_count = len(self.text)


class DocumentParser(Protocol):
    name: str
    version: str
    extensions: tuple[str, ...]

    def parse(self, data: bytes) -> ParsedDocument: ...


def _decode_utf8(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ParserError("invalid_encoding", "document is not valid UTF-8") from exc


def _library_version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:  # pragma: no cover - pinned dependency
        return "unavailable"


class TextParser:
    name = "stdlib_text"
    version = "1.0"
    extensions: tuple[str, ...] = (".txt", ".log")

    def parse(self, data: bytes) -> ParsedDocument:
        text = _decode_utf8(data).replace("\r\n", "\n").replace("\r", "\n")
        return ParsedDocument(
            text=text,
            page_count=1 if text else 0,
            parser_name=self.name,
            parser_version=self.version,
        )


def _markdown_inline_text(token: Any) -> str:
    if not token.children:
        return str(token.content)
    parts: list[str] = []
    for child in token.children:
        if child.type in {"text", "code_inline"}:
            parts.append(child.content)
        elif child.type == "softbreak":
            parts.append(" ")
        elif child.type == "hardbreak":
            parts.append("\n")
        elif child.type == "image":
            parts.append(child.content or "")
    return "".join(parts)


class MarkdownParser:
    """Markdown extraction through markdown-it-py while keeping heading markers."""

    name = "markdown_it"
    version = _library_version("markdown-it-py")
    extensions: tuple[str, ...] = (".md", ".markdown")

    def parse(self, data: bytes) -> ParsedDocument:
        raw = _decode_utf8(data)
        if not raw.strip():
            return ParsedDocument(
                text="",
                page_count=0,
                parser_name=self.name,
                parser_version=self.version,
            )
        try:
            tokens = MarkdownIt("commonmark").parse(raw)
        except Exception as exc:
            raise ParserError("corrupt_document", "Markdown could not be parsed") from exc
        parts: list[str] = []
        list_stack: list[str] = []
        item_counters: list[int] = []
        for token in tokens:
            if token.type in {"bullet_list_open", "ordered_list_open"}:
                list_stack.append("ol" if token.type == "ordered_list_open" else "ul")
                item_counters.append(0)
            elif token.type in {"bullet_list_close", "ordered_list_close"}:
                if list_stack:
                    list_stack.pop()
                    item_counters.pop()
            elif token.type == "list_item_open":
                if item_counters:
                    item_counters[-1] += 1
                    marker = (
                        f"{item_counters[-1]}. " if list_stack and list_stack[-1] == "ol" else "- "
                    )
                else:
                    marker = "- "
                parts.append(marker)
            elif token.type == "heading_open":
                parts.append("#" * int(token.tag[1:]) + " ")
            elif token.type == "inline":
                parts.append(_markdown_inline_text(token) + "\n")
            elif token.type in {"fence", "code_block"}:
                parts.append(str(token.content) + "\n")
        text = re.sub(r"\n{3,}", "\n\n", "".join(parts)).strip()
        return ParsedDocument(
            text=text,
            page_count=1 if text else 0,
            parser_name=self.name,
            parser_version=self.version,
        )


class CsvParser:
    name = "stdlib_csv"
    version = "1.0"
    extensions: tuple[str, ...] = (".csv",)

    def parse(self, data: bytes) -> ParsedDocument:
        text = _decode_utf8(data)
        try:
            rows = list(csv.reader(io.StringIO(text)))
        except csv.Error as exc:
            raise ParserError("corrupt_document", "CSV could not be parsed") from exc
        lines = [
            " | ".join(cell.strip() for cell in row) for row in rows if any(c.strip() for c in row)
        ]
        result = "\n".join(lines)
        return ParsedDocument(
            text=result,
            page_count=1 if result else 0,
            parser_name=self.name,
            parser_version=self.version,
        )


class JsonParser:
    name = "stdlib_json"
    version = "1.0"
    extensions: tuple[str, ...] = (".json",)

    def parse(self, data: bytes) -> ParsedDocument:
        try:
            payload = json.loads(_decode_utf8(data))
        except json.JSONDecodeError as exc:
            raise ParserError("corrupt_document", "JSON could not be parsed") from exc
        text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
        return ParsedDocument(
            text=text,
            page_count=1 if text else 0,
            parser_name=self.name,
            parser_version=self.version,
        )


class _TextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


class HtmlParser:
    """Main-content HTML extraction through trafilatura + lxml with stdlib fallback."""

    name = "trafilatura_lxml"
    version = _library_version("trafilatura")
    extensions: tuple[str, ...] = (".html", ".htm")

    def parse(self, data: bytes) -> ParsedDocument:
        raw = _decode_utf8(data)
        warnings: list[str] = []
        text = ""
        try:
            extracted = trafilatura.extract(
                raw,
                output_format="txt",
                include_comments=False,
                include_tables=True,
            )
        except Exception:
            extracted = None
        if extracted and extracted.strip():
            text = extracted.strip()
        else:
            parser = _TextHTMLParser()
            try:
                parser.feed(raw)
                parser.close()
            except Exception as exc:
                raise ParserError("corrupt_document", "HTML could not be parsed") from exc
            text = re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()
            if text:
                warnings.append("fallback_stdlib_html")
        return ParsedDocument(
            text=text,
            page_count=1 if text else 0,
            parser_name=self.name,
            parser_version=self.version,
            warnings=warnings,
        )


class DocxParser:
    name = "python_docx"
    version = _library_version("python-docx")
    extensions: tuple[str, ...] = (".docx",)

    def parse(self, data: bytes) -> ParsedDocument:
        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise ParserError("corrupt_document", "DOCX could not be parsed") from exc
        parts: list[str] = []
        for paragraph in document.paragraphs:
            line = paragraph.text.strip()
            if not line:
                continue
            style_name = getattr(paragraph.style, "name", None) or ""
            if style_name.lower().startswith("heading"):
                level_match = re.search(r"(\d+)", style_name)
                level = min(6, int(level_match.group(1))) if level_match else 1
                line = f"{'#' * level} {line}"
            parts.append(line)
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        text = "\n".join(parts)
        page_breaks = sum(
            1 for br in document.element.body.iter(qn("w:br")) if br.get(qn("w:type")) == "page"
        )
        page_count = (page_breaks + 1) if text else 0
        return ParsedDocument(
            text=text,
            page_count=page_count,
            parser_name=self.name,
            parser_version=self.version,
        )


class PdfParser:
    """PDF text extraction through pypdf."""

    name = "pypdf"
    version = _library_version("pypdf")
    extensions: tuple[str, ...] = (".pdf",)

    def parse(self, data: bytes) -> ParsedDocument:
        if not data.lstrip().startswith(b"%PDF-"):
            raise ParserError("corrupt_document", "file is not a PDF")
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise ParserError("corrupt_document", "PDF is encrypted")
            pages = list(reader.pages)
        except ParserError:
            raise
        except Exception as exc:
            raise ParserError("corrupt_document", "PDF could not be parsed") from exc
        warnings: list[str] = []
        texts: list[str] = []
        for page in pages:
            try:
                page_text = page.extract_text() or ""
            except Exception:
                page_text = ""
                if "page_extraction_failed" not in warnings:
                    warnings.append("page_extraction_failed")
            if page_text.strip():
                texts.append(page_text.strip())
        text = "\n".join(texts)
        if not text:
            raise ParserError("empty_extraction", "PDF contains no extractable text")
        return ParsedDocument(
            text=text,
            page_count=len(pages) or 1,
            parser_name=self.name,
            parser_version=self.version,
            warnings=warnings,
        )


PARSERS: dict[str, DocumentParser] = {
    ".txt": TextParser(),
    ".log": TextParser(),
    ".md": MarkdownParser(),
    ".markdown": MarkdownParser(),
    ".html": HtmlParser(),
    ".htm": HtmlParser(),
    ".csv": CsvParser(),
    ".json": JsonParser(),
    ".docx": DocxParser(),
    ".pdf": PdfParser(),
}

MIME_TO_EXTENSION = {
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/html": ".html",
    "text/csv": ".csv",
    "application/json": ".json",
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}


def resolve_parser(filename: str, content_type: str | None = None) -> DocumentParser:
    lowered = filename.lower()
    for extension, parser in PARSERS.items():
        if lowered.endswith(extension):
            return parser
    if content_type:
        inferred = MIME_TO_EXTENSION.get(content_type.split(";")[0].strip().lower())
        if inferred and inferred in PARSERS:
            return PARSERS[inferred]
    raise ParserError("unsupported_format", "file type is not supported")
