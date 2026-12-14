"""Create the platform (super) administrator or reset their password:

    python -m app.create_admin <username>

Salon staff logins are made by that administrator on the Platform screen.
"""
import getpass
import os
import sys

from sqlalchemy import select

from .admin import audit, hash_password
from .database import SessionLocal
from .models import PlatformUser


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.create_admin <username>")
    username = sys.argv[1]
    # ADMIN_PASSWORD is for automated tests; people are prompted.
    password = os.getenv("ADMIN_PASSWORD") or getpass.getpass("Password (12+ characters): ")
    if len(password) < 12:
        sys.exit("Password must be at least 12 characters")
    with SessionLocal() as db:
        user = db.scalar(select(PlatformUser).where(PlatformUser.username == username))
        if not user:
            user = PlatformUser(username=username)
            db.add(user)
        user.password_hash = hash_password(password)
        user.must_change_password = False
        audit(db, "cli", "platform.password_set", username)
        db.commit()
    print(f"Platform administrator '{username}' is ready.")


if __name__ == "__main__":
    main()
