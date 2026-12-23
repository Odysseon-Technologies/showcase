"""Accept an upload: check it in quarantine first, and only then keep it and queue it."""

import hashlib
import re
import unicodedata
import uuid
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.errors import ApiError
from app.models import Document, ProcessingJob
from app.pipeline.sandbox import ChildFailed, run_child
from app.services import audit, storage

SIGNATURES = [(b"%PDF-", "application/pdf", {".pdf"}), (b"\x89PNG\r\n\x1a\n", "image/png", {".png"}),
              (b"\xff\xd8\xff", "image/jpeg", {".jpg", ".jpeg"})]
REJECTIONS = {
    "EMPTY_FILE": "The file is empty.",
    "FILE_TOO_LARGE": "The file is larger than the upload limit.",
    "UNSUPPORTED_TYPE": "Only PDF, PNG and JPEG files are accepted.",
    "TYPE_MISMATCH": "The file's contents do not match its extension.",
    "ENCRYPTED_PDF": "The PDF is password protected. Upload an unlocked copy.",
    "CORRUPT_FILE": "The file is damaged and could not be opened.",
    "TOO_MANY_PAGES": "The PDF has more pages than the limit.",
    "PAGE_TOO_LARGE": "A page or image is too large to process safely.",
    "PROCESSING_TIMEOUT": "The file took too long to open, so it was rejected.",
    "PROCESSING_MEMORY_LIMIT": "The file needed too much memory to open, so it was rejected.",
    "PROCESSING_CRASHED": "The file could not be opened safely, so it was rejected.",
}


def display_name(name: str | None) -> str:
    """A harmless label for the screen. It is never used as a path."""
    base = re.split(r"[\\/]", name or "")[-1]
    clean = "".join(c for c in unicodedata.normalize("NFC", base) if unicodedata.category(c)[0] != "C").strip()
    return clean[-150:] or "unnamed"


def detect_type(head: bytes, name: str) -> str:
    for signature, mime, extensions in SIGNATURES:
        if head.startswith(signature):
            if Path(name).suffix.lower() not in extensions:
                raise ChildFailed("TYPE_MISMATCH", False)
            return mime
    raise ChildFailed("UNSUPPORTED_TYPE", False)


def accept_upload(db: Session, *, tenant_id: uuid.UUID, actor_id: uuid.UUID, filename: str | None, stream: BinaryIO) -> Document:
    name = display_name(filename)
    held = storage.quarantine_path()
    try:
        try:
            digest, size, head = _copy(stream, held)
            mime = detect_type(head, name)
            pages = run_child("inspect", held, mime, settings().inspect_timeout_seconds)["page_count"]
        except ChildFailed as failure:
            audit.record(db, tenant_id, "upload.rejected", actor_id=actor_id, filename=name, code=failure.code)
            db.commit()
            raise ApiError(422, failure.code, REJECTIONS[failure.code]) from None

        # One upload of the same bytes at a time, so a double click cannot hide a duplicate.
        db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"{tenant_id}|{digest}", 0))))
        original = db.scalar(select(Document.id).where(Document.tenant_id == tenant_id, Document.sha256 == digest)
                             .order_by(Document.created_at).limit(1))
        document_id = uuid.uuid4()
        key = storage.document_key(tenant_id, document_id, "original")
        document = Document(id=document_id, tenant_id=tenant_id, storage_key=key, original_filename=name, sha256=digest,
                            mime=mime, byte_size=size, page_count=pages, uploaded_by=actor_id, duplicate_of_id=original)
        db.add(document)
        db.flush()
        db.add(ProcessingJob(tenant_id=tenant_id, document_id=document_id))
        audit.record(db, tenant_id, "document.uploaded", actor_id=actor_id, document_id=document_id, filename=name,
                     sha256=digest, bytes=size, pages=pages, duplicate_of=str(original) if original else None)
        storage.keep(held, tenant_id, key)
        try:
            db.commit()
        except Exception:
            storage.remove_document(tenant_id, document_id)
            raise
        return document
    finally:
        held.unlink(missing_ok=True)


def _copy(stream: BinaryIO, target: Path) -> tuple[str, int, bytes]:
    digest, size, head = hashlib.sha256(), 0, b""
    with target.open("wb") as out:
        while chunk := stream.read(1024 * 256):
            size += len(chunk)
            if size > settings().max_upload_bytes:
                raise ChildFailed("FILE_TOO_LARGE", False)
            head = head or chunk[:16]
            digest.update(chunk)
            out.write(chunk)
    if size == 0:
        raise ChildFailed("EMPTY_FILE", False)
    return digest.hexdigest(), size, head
