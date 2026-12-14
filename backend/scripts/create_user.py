"""Create a user, or reset a user's password, for the optional login.

Run from backend/:

    python -m scripts.create_user dean --role admin
    python -m scripts.create_user registrar            (a viewer)
    python -m scripts.create_user dean --reset-password

The password is asked for twice and never echoed or stored in plain text.
"""

import argparse
import getpass
import sys

from app.database.database import SessionLocal
from app.services.auth_service import ROLES, AuthError, AuthService


def ask_password() -> str:

    first = getpass.getpass("Password (8 characters or more): ")
    second = getpass.getpass("Type it again: ")

    if first != second:
        sys.exit("The two passwords did not match. Nothing was changed.")

    return first


def main() -> None:

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("username")
    parser.add_argument("--role", choices=ROLES, default="viewer")
    parser.add_argument("--name", dest="display_name", default=None, help="Name shown in the app")
    parser.add_argument("--reset-password", action="store_true", help="Change an existing user's password")
    args = parser.parse_args()

    service = AuthService()
    db = SessionLocal()

    try:
        if args.reset_password:
            user = service.by_username(db, args.username)

            if user is None:
                sys.exit(f"No user called {args.username!r}.")

            service.set_password(db, user, ask_password())
            print(f"Password changed for {user.username}.")
            return

        user = service.create_user(db, args.username, ask_password(), args.role, args.display_name)
        print(f"Created {user.role} {user.username}.")

    except AuthError as error:
        sys.exit(str(error))

    finally:
        db.close()


if __name__ == "__main__":
    main()
