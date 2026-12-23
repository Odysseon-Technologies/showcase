"""Private file storage outside the web root. Paths are built only from generated IDs."""

import os
import shutil
import uuid
from pathlib import Path

from app.config import settings


def _root() -> Path:
    return settings().storage_dir.resolve()


def document_key(tenant_id: uuid.UUID, document_id: uuid.UUID, name: str) -> str:
    return f"{tenant_id}/{document_id}/{name}"


def path_for(tenant_id: uuid.UUID, key: str) -> Path:
    """Resolve a stored key, refusing anything outside this tenant's own folder."""
    home = _root() / str(tenant_id)
    path = (_root() / key).resolve()
    if not path.is_relative_to(home):
        raise PermissionError("storage key is outside the tenant folder")
    return path


def quarantine_path() -> Path:
    folder = _root() / "quarantine"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / uuid.uuid4().hex


def keep(source: Path, tenant_id: uuid.UUID, key: str) -> None:
    target = path_for(tenant_id, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(source, target)


def remove_document(tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
    shutil.rmtree(path_for(tenant_id, document_key(tenant_id, document_id, "")), ignore_errors=True)
