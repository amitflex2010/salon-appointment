"""Create a dashboard user or reset their password: python -m app.create_admin <username>"""
import getpass
import os
import sys

from sqlalchemy import select

from .admin import audit, hash_password
from .database import SessionLocal
from .models import AdminUser


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.create_admin <username>")
    username = sys.argv[1]
    # ADMIN_PASSWORD is for automated tests; people are prompted.
    password = os.getenv("ADMIN_PASSWORD") or getpass.getpass("Password (12+ characters): ")
    if len(password) < 12:
        sys.exit("Password must be at least 12 characters")
    with SessionLocal() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.username == username))
        if not user:
            user = AdminUser(username=username)
            db.add(user)
        user.password_hash = hash_password(password)
        audit(db, "cli", "admin.password_set", username)
        db.commit()
    print(f"Admin user '{username}' is ready.")


if __name__ == "__main__":
    main()
