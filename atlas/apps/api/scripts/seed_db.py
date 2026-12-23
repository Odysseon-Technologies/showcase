"""Load the synthetic demo workspaces into the database. Run migrations first."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import session_factory  # noqa: E402
from app.models import Tenant  # noqa: E402
from app.services.seed import create_demo_users, load_tenant  # noqa: E402

WORKSPACES = {
    "northwind-distribution": ("Northwind Distribution (synthetic)", "wholesale_distributor"),
    "saffron-kitchens": ("Saffron Kitchens (synthetic)", "restaurant_group"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[3] / "fixtures" / "synthetic")
    args = parser.parse_args()
    if settings.env not in ("dev", "demo", "test"):
        sys.exit("Refused: demo data may only be loaded when ATLAS_ENV is dev, demo or test.")
    if not (args.data / "manifest.json").exists():
        sys.exit(f"No synthetic data in {args.data}. Run scripts/generate_synthetic.py first.")
    with session_factory() as db:
        for slug, (name, pack) in WORKSPACES.items():
            start = time.perf_counter()
            for kind, row in load_tenant(db, slug, name, args.data / slug, industry_pack=pack).items():
                print(f"{slug:24} {kind:22} {row['status']:15} loaded {row['loaded']:>6}  rejected {row['rejected']}")
            print(f"{slug:24} {time.perf_counter() - start:.1f} s")
            password = os.environ.get("ATLAS_DEMO_PASSWORD", "")
            if password:
                tenant = db.scalars(select(Tenant).where(Tenant.slug == slug)).one()
                print("users:", ", ".join(create_demo_users(db, tenant, password)))
    if not os.environ.get("ATLAS_DEMO_PASSWORD"):
        print("No demo users created: set ATLAS_DEMO_PASSWORD to create them.")


if __name__ == "__main__":
    main()
