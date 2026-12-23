"""Delete the files of finished documents that are older than their workspace allows.

    prism cleanup          only lists them
    prism cleanup --yes    deletes the original file, the page pictures and the page text. This cannot be undone.

A workspace without "retention_days" in its settings keeps everything.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models import Tenant  # noqa: E402
from app.services.retention import delete_content, due  # noqa: E402

really = "--yes" in sys.argv
with Session(create_engine(os.environ["PRISM_OWNER_DATABASE_URL"]), expire_on_commit=False) as db:
    for tenant in list(db.scalars(select(Tenant).order_by(Tenant.name))):
        days = tenant.settings.get("retention_days")
        if not days:
            print(f"{tenant.name}: keeps everything (no retention_days setting)")
            continue
        documents = due(db, tenant, int(days))
        print(f"{tenant.name}: {len(documents)} finished documents older than {days} days")
        for document in documents:
            print(f"  {'deleting the files of' if really else 'would delete the files of'} {document.original_filename}")
            if really:
                delete_content(db, document, int(days))
        db.commit()
if not really:
    print("Nothing was deleted. Add --yes to delete.")
