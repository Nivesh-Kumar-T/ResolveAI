"""Local administrator account provisioning with masked password prompts."""
import argparse
from getpass import getpass
from sqlalchemy import update

from app.database import build_engine
from app.security import ROLES, USERNAME, set_account
from app.security_models import accounts
from app.settings import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--role", choices=sorted(ROLES), default="viewer")
    parser.add_argument("--disable", action="store_true")
    args = parser.parse_args()
    if not USERNAME.fullmatch(args.username):
        parser.error("Invalid username")
    engine = build_engine(Settings())
    try:
        if args.disable:
            with engine.begin() as connection:
                result = connection.execute(update(accounts).where(accounts.c.username == args.username)
                    .values(enabled=False, session_epoch=accounts.c.session_epoch + 1))
                if result.rowcount != 1:
                    parser.error("Account does not exist")
            print("Account disabled and sessions revoked.")
        else:
            password = getpass("New password (12 or more characters): ")
            if password != getpass("Confirm password: "):
                parser.error("Passwords do not match")
            set_account(engine, args.username, password, args.role)
            print("Account saved and previous sessions revoked.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
