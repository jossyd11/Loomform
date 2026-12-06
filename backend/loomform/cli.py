"""Operator commands. Example: python -m loomform.cli create-admin you@example.com"""
import argparse
import getpass
import os
import sys

from sqlalchemy import select

from .config import get_settings
from .context import build_context
from .models import User
from .security import hash_password


def create_admin(email: str, password: str) -> None:
    if len(password) < 10:
        sys.exit("Password must be at least 10 characters.")
    ctx = build_context(get_settings())
    with ctx.db.session() as s:
        email = email.strip().lower()
        user = s.scalar(select(User).where(User.email == email))
        if user:
            user.is_admin, user.is_active, user.password_hash = True, True, hash_password(password)
            print(f"Updated existing user {email} as administrator.")
        else:
            s.add(User(email=email, password_hash=hash_password(password), is_admin=True))
            print(f"Created administrator {email}.")


def main() -> None:
    p = argparse.ArgumentParser(prog="loomform")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin", help="create or promote an administrator")
    a.add_argument("email")
    sub.add_parser("check-licenses", help="lint licenses.yaml")
    sub.add_parser("migrate", help="create or upgrade the database schema")
    sub.add_parser("db-status", help="show the current and latest schema revision")
    args = p.parse_args()
    if args.cmd == "create-admin":
        pw = os.environ.get("LOOMFORM_ADMIN_PASSWORD") or getpass.getpass("Password (min 10 characters): ")
        create_admin(args.email, pw)
    elif args.cmd == "migrate":
        from . import migrate
        from .db import Database
        db = Database(get_settings())
        migrate.upgrade(engine=db.engine)
        print(f"Database at revision {migrate.current_revision(db.engine)}.")
    elif args.cmd == "db-status":
        from . import migrate
        from .db import Database
        db = Database(get_settings())
        cur, head = migrate.current_revision(db.engine), migrate.head_revision()
        print(f"current={cur} latest={head} {'OK' if cur == head else 'NEEDS MIGRATION'}")
        sys.exit(0 if cur == head else 1)
    elif args.cmd == "check-licenses":
        from .licensing import Register
        problems = Register.load(get_settings().licenses_file).lint()
        print("\n".join(problems) or "licenses.yaml OK")
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
