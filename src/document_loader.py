
import io
from pypdf import PdfReader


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
