from html.parser import HTMLParser
import io
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile
from pypdf import PdfReader

WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._chunks = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "noscript"}:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag.lower() in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4"}:
            self._chunks.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0 and data:
            self._chunks.append(data)

    def get_text(self):
        lines = [line.strip() for line in "".join(self._chunks).splitlines()]
        return "\n".join(line for line in lines if line)


def load_pdf(pdf_source):
    """Extract text from every page of a PDF path or binary stream."""

    reader = PdfReader(pdf_source)
    pages = []

    for page_number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""

        pages.append({
            "page_number": page_number,
            "text": text
        })

    return pages


def load_pdf_bytes(data):
    """Extract text from raw PDF bytes in memory."""
    return load_pdf(io.BytesIO(data))


def load_text_bytes(data):
    """Extract text from plain text, markdown, or CSV bytes."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return [{"page_number": 1, "text": text}]


def load_json_bytes(data):
    """Extract readable text from JSON bytes."""
    raw = load_text_bytes(data)[0]["text"]
    try:
        parsed = json.loads(raw)
        formatted = json.dumps(parsed, indent=2, ensure_ascii=False)
    except Exception:
        formatted = raw
    return [{"page_number": 1, "text": formatted}]


def load_html_bytes(data):
    """Extract visible text from HTML bytes using Python's HTMLParser."""
    raw = load_text_bytes(data)[0]["text"]
    parser = _HTMLTextExtractor()
    parser.feed(raw)
    parser.close()
    return [{"page_number": 1, "text": parser.get_text()}]


def load_docx_bytes(data):
    """Extract paragraph text from DOCX bytes using Python's zip/XML stdlib."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if "word/document.xml" not in archive.namelist():
                raise ValueError("Invalid DOCX file: missing word/document.xml.")
            xml_bytes = archive.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid DOCX file.") from exc

    root = ET.fromstring(xml_bytes)
    paragraphs = []
    for para in root.iter(f"{WORD_NS}p"):
        parts = []
        for elem in para.iter():
            if elem.tag == f"{WORD_NS}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{WORD_NS}tab":
                parts.append(" ")
            elif elem.tag == f"{WORD_NS}br":
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)

    return [{"page_number": 1, "text": "\n\n".join(paragraphs)}]


BYTE_LOADERS = {
    ".pdf": load_pdf_bytes,
    ".docx": load_docx_bytes,
    ".txt": load_text_bytes,
    ".md": load_text_bytes,
    ".csv": load_text_bytes,
    ".json": load_json_bytes,
    ".html": load_html_bytes,
    ".htm": load_html_bytes,
}
SUPPORTED_EXTENSIONS = tuple(BYTE_LOADERS.keys())


def load_document_bytes(filename, data):
    """Dispatch document text extraction based on file extension."""
    ext = Path(filename or "").suffix.lower()
    loader = BYTE_LOADERS.get(ext)
    if loader is None:
        supported = ", ".join(SUPPORTED_EXTENSIONS)
        raise ValueError(f"Unsupported file type. Supported formats: {supported}.")
    return loader(data)
