"""From a file to a document type and its values. Used by the application and by the accuracy test alike."""

from pathlib import Path

from app.domain.schemas import all_schemas
from app.pipeline.extract import Found, document_kind, extract
from app.pipeline.reader import PageText, read, turned


def understand(path: Path, mime: str, max_pages: int, max_pixels: int, date_order: str,
               kind: str | None = None) -> tuple[list[PageText], str | None, list[Found]]:
    schemas = all_schemas()
    pages = read(path, mime, max_pages, max_pixels)
    if document_kind(pages, schemas) is None:
        pages = _upright(pages, schemas)
    found_kind, fields = extract(pages, schemas, date_order, kind)
    return pages, found_kind, fields


def _upright(pages: list[PageText], schemas: dict) -> list[PageText]:
    """A scan without a readable title may lie on its side. Turn the first page until a title appears, or leave everything as it was."""
    if pages[0].source != "ocr":
        return pages
    for degrees in (90, 270, 180):
        first = turned(pages[0], degrees)
        if document_kind([first], schemas):
            return [first, *(turned(p, degrees) if p.source == "ocr" else p for p in pages[1:])]
    return pages
