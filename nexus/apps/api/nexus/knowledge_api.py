import base64
import binascii
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .db import rows
from .foundation import Staff
from .knowledge import ingest, publish
from .security import Database, require_roles

router = APIRouter(prefix="/knowledge")
KnowledgeEditor = Annotated[object, Depends(require_roles({"admin", "supervisor"}))]


class Upload(BaseModel, extra="forbid"):
    slug: str = Field(pattern=r"^[a-z0-9-]{1,60}$")
    title: str = Field(min_length=1, max_length=120)
    visibility: Literal["public", "staff"]
    file_type: Literal["md", "txt", "pdf"]
    source_base64: str = Field(min_length=1, max_length=349528)


class Publication(BaseModel, extra="forbid"):
    version: int | None = Field(default=None, ge=1)
    approved: Literal[True]


@router.get("/documents")
def documents(db: Database, staff: Staff, after: str = Query(default="", max_length=60)):
    return rows(db, """
        SELECT d.id,d.slug,d.title,d.visibility,d.published_version,max(v.version) AS latest_version
        FROM knowledge_documents d JOIN document_versions v ON (d.tenant_id,d.id)=(v.tenant_id,v.document_id)
        WHERE d.tenant_id=:tenant AND d.slug>:after
        GROUP BY d.tenant_id,d.id ORDER BY d.slug LIMIT 50
    """, tenant=staff.tenant_id, after=after).all()


@router.post("/documents", status_code=201)
def upload(form: Upload, db: Database, staff: KnowledgeEditor):
    try:
        source = base64.b64decode(form.source_base64, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "Invalid document encoding") from None
    document, version = ingest(db, staff.tenant_id, form.slug, form.title, form.visibility, form.file_type, source)
    db.commit()
    return {"id": document, "version": version}


@router.get("/documents/{document_id}/versions/{version}")
def preview(document_id: UUID, version: int, db: Database, staff: Staff):
    results = rows(db, """
        SELECT ordinal,section,page,body FROM knowledge_chunks
        WHERE tenant_id=:tenant AND document_id=:id AND version=:version ORDER BY ordinal
    """, tenant=staff.tenant_id, id=document_id, version=version).all()
    if not results:
        raise HTTPException(404, "Document version not found")
    return results


@router.post("/documents/{document_id}/publish")
def set_publication(document_id: UUID, form: Publication, db: Database, staff: KnowledgeEditor):
    publish(db, staff.tenant_id, document_id, form.version, staff.user_id)
    db.commit()
    return {"id": document_id, "published_version": form.version}
