"""Document schemas are configuration files, not code. See config/schemas."""

import json
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel

from app.config import ROOT

Kind = Literal["text", "reference", "date", "currency", "money", "quantity"]


class FieldDef(BaseModel):
    key: str
    label: str
    kind: Kind
    required: bool
    aliases: list[str]
    fallback: Literal["heading", "money_prefix"] | None = None
    after_table: bool = False
    words: list[str] = []  # a column heading that contains one of these is probably this column


class DocumentSchema(BaseModel):
    key: str
    version: int
    label: str
    titles: list[str]
    fields: list[FieldDef]
    line_columns: list[FieldDef]
    ignore_rows: list[str]
    other_labels: list[str] = []  # printed labels PRISM does not need, so they are never taken for a value

    def definition(self, key: str, is_line: bool) -> FieldDef:
        return next(f for f in (self.line_columns if is_line else self.fields) if f.key == key)


@lru_cache
def all_schemas() -> dict[str, DocumentSchema]:
    """The newest version of each document type."""
    found: dict[str, DocumentSchema] = {}
    for path in sorted((ROOT / "config" / "schemas").glob("*.json")):
        schema = DocumentSchema.model_validate(json.loads(path.read_text(encoding="utf-8")))
        if schema.key not in found or found[schema.key].version < schema.version:
            found[schema.key] = schema
    return found
