"""Create a workspace with its first admin, or let an admin who is locked out in again. Run by the operator, with the owner URL.

    python scripts/workspace.py create acme "Acme Foods" anna@acme.example --currency INR
    python scripts/workspace.py rescue acme anna@acme.example

Both print a one-time link that is valid for 72 hours. Hand it over in a way that only that person can read.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.auth_routes import Email  # noqa: E402
from app.api.member_routes import new_link  # noqa: E402
from app.db import session_factory  # noqa: E402
from app.models import AuditEvent, Membership, Role, Tenant, User  # noqa: E402
from app.packs import PACKS  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("slug")
    create.add_argument("name")
    create.add_argument("email")
    create.add_argument("--currency", default="INR")
    create.add_argument("--timezone", default="Asia/Kolkata")
    create.add_argument("--pack", choices=sorted(PACKS), default="wholesale_distributor")
    rescue = commands.add_parser("rescue")
    rescue.add_argument("slug")
    rescue.add_argument("email")
    args = parser.parse_args()
    try:
        email = TypeAdapter(Email).validate_python(args.email)
    except ValidationError:
        sys.exit("That is not an email address.")

    with session_factory() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == args.slug))
        user = db.scalar(select(User).where(User.email == email))
        path, link_hash, expires = new_link(args.slug)
        if args.command == "create":
            if tenant or user:
                sys.exit("This workspace or this address exists already.")
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", args.slug) or not re.fullmatch(r"[A-Z]{3}", args.currency):
                sys.exit("Use small letters, digits and hyphens for the workspace, and a currency code such as INR.")
            tenant = Tenant(slug=args.slug, name=args.name, currency=args.currency, timezone=args.timezone, industry_pack=args.pack)
            user = User(email=email, password_hash="")
            db.add_all([tenant, user])
            db.flush()
            db.add(Membership(tenant_id=tenant.id, user_id=user.id, role=Role.admin))
        else:
            member = tenant and user and db.scalar(select(Membership).where(
                Membership.tenant_id == tenant.id, Membership.user_id == user.id, Membership.role == Role.admin))
            if not (tenant and user and member):
                sys.exit("There is no such admin in this workspace.")
            member.active = True
            user.clear_second_factor()
            user.password_hash = ""  # without the second step, the old password alone must not open the account
            user.session_version += 1
        user.link_hash, user.link_expires_at = link_hash, expires
        db.add(AuditEvent(tenant_id=tenant.id, actor_user_id=None, action=f"operator.{args.command}", entity="app_user",
                          entity_id=str(user.id), detail={"email": email}))
        db.commit()
    print(f"Put the address of your server in front of this link. It works once, until {expires:%Y-%m-%d %H:%M} UTC:\n{path}")


if __name__ == "__main__":
    main()
