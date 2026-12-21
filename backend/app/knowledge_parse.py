"""Bounded, offline text extraction for accepted document formats."""
import io
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import PurePath

from pypdf import PdfReader, apply_configuration

TYPES = {".pdf", ".md", ".txt", ".html", ".htm", ".json"}
MAX_TEXT = 2_000_000
MAX_PAGES = 200


@dataclass(frozen=True)
class Section:
    text: str
    heading: str | None = None
    page: int | None = None


def validate_file(filename: str, payload: bytes, limit: int) -> str:
    if not payload or len(payload) > limit:
        raise ValueError("invalid_size")
    if len(filename) > 255 or filename in ("", ".", "..") or re.search(r'[\\/:\x00-\x1f]', filename):
        raise ValueError("invalid_filename")
    suffix = PurePath(filename).suffix.lower()
    if suffix not in TYPES:
        raise ValueError("unsupported_type")
    if suffix == ".pdf":
        if not payload.startswith(b"%PDF-"):
            raise ValueError("invalid_pdf")
    else:
        decoded = payload.decode("utf-8-sig")
        if any(ord(c) < 32 and c not in "\n\r\t" for c in decoded):
            raise ValueError("invalid_text")
    return suffix


def markdown(text: str) -> list[Section]:
    sections, lines, headings = [], [], []
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            symbol = marker[1][0]
            if fence is None:
                fence = symbol
            elif fence == symbol:
                fence = None
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line) if fence is None else None
        if heading:
            sections.append(Section("\n".join(lines), " / ".join(h[1] for h in headings) or None))
            lines = []
            level = len(heading[1])
            headings = [h for h in headings if h[0] < level]
            headings.append((level, heading[2]))
        else:
            lines.append(line)
    sections.append(Section("\n".join(lines), " / ".join(h[1] for h in headings) or None))
    return sections


class HTMLSections(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines = []
        self.hidden = []
        self.heading = None

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "template", "noscript"}:
            self.hidden.append(tag)
        if self.hidden:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self.heading = tag
            self.lines.append("\n" + "#" * int(tag[1]) + " ")
        elif tag in {"p", "div", "li", "br", "pre", "tr", "section"}:
            self.lines.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
            return
        if tag == self.heading:
            self.lines.append("\n")
            self.heading = None
        elif tag in {"p", "div", "li", "pre", "tr", "section"}:
            self.lines.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.lines.append(data)


def pdf_sections(payload: bytes) -> list[Section]:
    with apply_configuration(maximum_declared_stream_length=8_000_000, zlib_maximum_output_length=8_000_000,
            lzw_maximum_output_length=8_000_000, ascii85_maximum_output_length=8_000_000,
            array_based_stream_maximum_output_length=8_000_000, run_length_maximum_output_length=8_000_000,
            brotli_maximum_output_length=8_000_000, jbig2_maximum_output_length=8_000_000,
            stream_decoding_work_maximum_length=32_000_000, stream_filters_maximum_length=8,
            page_tree_maximum_page_entries=MAX_PAGES, jbig2dec_binary=None):
        reader = PdfReader(io.BytesIO(payload), strict=True, xref_stream_maximum_entries=50_000, xref_rebuild_maximum_entries=50_000)
        if reader.is_encrypted or len(reader.pages) > MAX_PAGES:
            raise ValueError("pdf_limit")
        root = reader.trailer["/Root"]
        names = root.get("/Names")
        if "/OpenAction" in root or "/AA" in root or (names and any(key in names.get_object() for key in ("/EmbeddedFiles", "/JavaScript"))):
            raise ValueError("pdf_active_content")
        sections = []
        total = 0
        for number, page in enumerate(reader.pages, 1):
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > 8_000_000:
                raise ValueError("pdf_limit")
            text = page.extract_text() or ""
            total += len(text)
            if total > MAX_TEXT:
                raise ValueError("text_limit")
            sections.append(Section(text, page=number))
        return sections


def extract(filename: str, payload: bytes, limit: int) -> list[Section]:
    suffix = validate_file(filename, payload, limit)
    if suffix == ".pdf":
        sections = pdf_sections(payload)
    else:
        text = payload.decode("utf-8-sig")
        if suffix == ".json":
            data = json.loads(text)
            if not isinstance(data, dict) or not data:
                raise ValueError("invalid_incident")
            sections = [Section(json.dumps(value, ensure_ascii=False, indent=2), key) for key, value in data.items()]
        elif suffix in {".html", ".htm"}:
            parser = HTMLSections()
            parser.feed(text)
            sections = markdown("".join(parser.lines))
        else:
            sections = markdown(text) if suffix == ".md" else [Section(text)]
    sections = [Section(s.text.strip(), s.heading, s.page) for s in sections if s.text.strip()]
    if not sections or sum(len(s.text) + len(s.heading or "") for s in sections) > MAX_TEXT:
        raise ValueError("empty_or_large_text")
    return sections
