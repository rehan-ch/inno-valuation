"""``python -m app.platform_admins grant|revoke <email>``: make an account platform staff,
or stop it being so (P8.08).

Run on the server (for example in the API container). The admin panel cannot do this
itself, so that no admin account can make more of them. Each change is recorded in the
audit trail with no actor, as done from the server. Platform staff belong to no
organisation, so an account that has one is refused.
"""
# ruff: noqa: T201 (a command-line tool: it prints)

import argparse
import sys

from sqlalchemy import select

from app.core.emails import normalise_email
from app.core.errors import AppError
from app.db.session import SessionLocal
from app.models import User
from app.services.admin import set_platform_admin


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.platform_admins")
    parser.add_argument("action", choices=("grant", "revoke"))
    parser.add_argument("email")
    args = parser.parse_args(argv)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == normalise_email(args.email)))
        if user is None:
            print("No account has that email. The person signs up first.")
            return 1
        if args.action == "grant" and user.email_verified_at is None:
            print("That account has not confirmed its email yet.")
            return 1
        try:
            changed = set_platform_admin(db, user, admin=args.action == "grant")
        except AppError as error:
            print(error.message)
            return 1
        state = "a platform admin" if user.is_platform_admin else "not a platform admin"
        print(f"{'Done' if changed else 'Nothing to change'}: the account is {state}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
