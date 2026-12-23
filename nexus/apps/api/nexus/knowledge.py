"""Tenant-scoped publication and SQL full-text retrieval."""
from functools import lru_cache
from hashlib import sha256
import json
import re
import subprocess
import sys
from uuid import uuid4

from fastapi import HTTPException

from .config import ROOT
from .db import execute, rows

CHUNK_SIZE = 520
CHUNK_OVERLAP = 55
MAX_CHUNKS = 200
MAX_DOCUMENT_BYTES = 262144
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$")
WORDS = re.compile(r"[^\W_]+", flags=re.UNICODE)


def sections(source: bytes, kind: str):
    if not source or len(source) > MAX_DOCUMENT_BYTES:
        raise HTTPException(422, "Upload a document of up to 256 KiB")
    if kind == "pdf":
        try:
            result = subprocess.run(
                [sys.executable, "-m", "nexus.pdf_text"], input=source, capture_output=True,
                timeout=5, check=True,
            )
            return [(f"Page {page}", page, value) for page, value in json.loads(result.stdout)]
        except (subprocess.SubprocessError, ValueError):
            raise HTTPException(422, "Unable to read a bounded text PDF") from None

    try:
        text = source.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "Document text must be UTF-8") from None
    if "\x00" in text:
        raise HTTPException(422, "Document contains unsupported characters")
    heading = "Document"
    parts = []
    current = []
    for line in text.splitlines():
        title = HEADING.match(line) if kind == "md" else None
        if title:
            if current:
                parts.append((heading, None, "\n".join(current)))
            heading, current = title.group(1)[:120], []
        else:
            current.append(line)
    if current:
        parts.append((heading, None, "\n".join(current)))
    return parts


def chunks(source: bytes, kind: str):
    result = []
    for section, page, content in sections(source, kind):
        body = " ".join(content.split())
        start = 0
        while start < len(body):
            end = min(start + CHUNK_SIZE, len(body))
            if end < len(body):
                boundary = body.rfind(" ", start + CHUNK_SIZE // 2, end)
                if boundary > start:
                    end = boundary
            result.append({"section": section, "page": page, "body": body[start:end].strip()})
            if len(result) > MAX_CHUNKS:
                raise HTTPException(422, "The document exceeds the indexed text limit")
            if end == len(body):
                break
            start = body.find(" ", end - CHUNK_OVERLAP, end) + 1
            if start == 0:
                start = end
    if not result:
        raise HTTPException(422, "The document has no readable text")
    return result


def ingest(db, tenant, slug, title, visibility, kind, source):
    parsed = chunks(source, kind)
    checksum = sha256(source).hexdigest()
    execute(db, """
        INSERT INTO knowledge_documents (tenant_id,id,slug,title,visibility)
        VALUES (:tenant,:id,:slug,:title,:visibility) ON CONFLICT (tenant_id,slug) DO NOTHING
    """, tenant=tenant, id=uuid4(), slug=slug, title=title, visibility=visibility)
    document = rows(db, """
        SELECT id,title,visibility FROM knowledge_documents WHERE tenant_id=:tenant AND slug=:slug FOR UPDATE
    """, tenant=tenant, slug=slug).one()
    if document.title != title or document.visibility != visibility:
        raise HTTPException(409, "Document title and visibility must match the existing document")
    seen = rows(db, """
        SELECT version FROM document_versions WHERE tenant_id=:tenant AND document_id=:id AND checksum=:checksum
    """, tenant=tenant, id=document.id, checksum=checksum).one_or_none()
    if seen is not None:
        return document.id, seen.version
    version = execute(db, """
        SELECT coalesce(max(version),0) + 1 FROM document_versions WHERE tenant_id=:tenant AND document_id=:id
    """, tenant=tenant, id=document.id).scalar_one()
    execute(db, """
        INSERT INTO document_versions (tenant_id,document_id,version,file_type,checksum)
        VALUES (:tenant,:id,:version,:kind,:checksum)
    """, tenant=tenant, id=document.id, version=version, kind=kind, checksum=checksum)
    for ordinal, chunk in enumerate(parsed):
        execute(db, """
            INSERT INTO knowledge_chunks (tenant_id,document_id,version,ordinal,section,page,body)
            VALUES (:tenant,:id,:version,:ordinal,:section,:page,:body)
        """, tenant=tenant, id=document.id, version=version, ordinal=ordinal, **chunk)
    return document.id, version


def publish(db, tenant, document, version, actor):
    current = rows(db, """
        SELECT published_version FROM knowledge_documents WHERE tenant_id=:tenant AND id=:id FOR UPDATE
    """, tenant=tenant, id=document).one_or_none()
    if current is None:
        raise HTTPException(404, "Document not found")
    if version is not None and rows(db, """
        SELECT version FROM document_versions WHERE tenant_id=:tenant AND document_id=:id AND version=:version
    """, tenant=tenant, id=document, version=version).one_or_none() is None:
        raise HTTPException(404, "Document version not found")
    if current.published_version == version:
        return
    execute(db, """
        UPDATE knowledge_documents SET published_version=:version, updated_at=now() WHERE tenant_id=:tenant AND id=:id
    """, version=version, tenant=tenant, id=document)
    execute(db, """
        INSERT INTO audit_events (tenant_id,kind,subject_id,actor_kind,actor_id)
        VALUES (:tenant,:kind,:id,'staff',:actor)
    """, tenant=tenant, kind="knowledge.published" if version else "knowledge.unpublished",
        id=document, actor=actor)


@lru_cache(maxsize=1)
def retrieval_topics():
    return json.loads((ROOT / "fixtures/retrieval_topics.json").read_text(encoding="utf-8"))


def retrieve(db, tenant, question):
    workspace = execute(db, "SELECT slug FROM tenants WHERE id=:tenant", tenant=tenant).scalar_one()
    normalized = question.casefold()
    topics = retrieval_topics().get(workspace, [])
    focus = next((section for section, *terms in topics if any(
        re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", normalized) for term in terms
    )), "")
    terms = list(dict.fromkeys(word.lower() for word in WORDS.findall(question) if 1 < len(word) < 45 and word.lower() not in {"workshop","customer","customers","guesthouse"}))[:24]
    if not terms:
        return []
    return rows(db, """
        WITH query AS (SELECT websearch_to_tsquery('english', :query) AS terms)
        SELECT d.id AS document_id,d.title,c.version,c.section,c.page,c.ordinal,c.body
        FROM knowledge_documents d JOIN knowledge_chunks c
            ON (c.tenant_id,c.document_id,c.version)=(d.tenant_id,d.id,d.published_version)
        CROSS JOIN query
        WHERE d.tenant_id=:tenant AND d.visibility='public'
            AND (c.search_vector @@ query.terms OR c.section=:focus)
        ORDER BY (c.section=:focus) DESC, ts_rank_cd(c.search_vector,query.terms) DESC, d.id, c.ordinal LIMIT 4
    """, tenant=tenant, focus=focus, query=" OR ".join(terms)).all()
