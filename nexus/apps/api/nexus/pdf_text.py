"""Bounded extraction process for small text PDFs."""
from io import BytesIO
import json
import sys

from pypdf import PdfReader

MAX_PDF_PAGES = 12
MAX_PDF_BYTES = 262144


def main():
    source = sys.stdin.buffer.read(MAX_PDF_BYTES + 1)
    if len(source) > MAX_PDF_BYTES:
        raise ValueError("PDF too large")
    pdf = PdfReader(BytesIO(source), strict=True)
    if pdf.is_encrypted or len(pdf.pages) > MAX_PDF_PAGES:
        raise ValueError("PDF must be readable and at most 12 pages")
    extracted = []
    for number, page in enumerate(pdf.pages, start=1):
        content = page.get_contents()
        if content is not None and len(content.get_data()) > 512_000:
            raise ValueError("Decoded PDF page too large")
        extracted.append((number, page.extract_text()[:16000]))
    print(json.dumps(extracted))


if __name__ == "__main__":
    main()
