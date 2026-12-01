"""Server-side admin commands. Run on the server, never exposed on the web.

python -m app.cli grant-platform-admin --email you@example.com --role superadmin
"""

import argparse
import sys

from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.core.tenancy import set_platform_admin_context


def grant_platform_admin(email: str, role: str) -> int:
    from app.modules.identity.service import find_user_by_email
    from app.modules.platform.service import PlatformError, add_admin

    with Session(get_engine()) as db:
        user = find_user_by_email(db, email)
        if user is None:
            print(f"No user with email {email}. Sign up on the website first.", file=sys.stderr)
            return 1
        set_platform_admin_context(db, user.id)
        try:
            add_admin(db, None, email=email, role=role)
        except PlatformError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        db.commit()
    print(f"{email} is now a platform {role}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    g = sub.add_parser("grant-platform-admin", help="Make an existing user a platform admin")
    g.add_argument("--email", required=True)
    g.add_argument("--role", choices=["superadmin", "support"], default="superadmin")
    args = parser.parse_args(argv)
    if args.command == "grant-platform-admin":
        return grant_platform_admin(args.email, args.role)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
