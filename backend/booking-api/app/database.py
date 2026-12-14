"""Database sessions, scoped to one salon.

Every transaction switches to the `salon_app` role and names its salon, so
PostgreSQL row-level security hides every other salon's rows. A session with no
salon sees no salon data at all. `system_session` keeps the owner's rights, for
the few jobs that work across salons (the email and calendar queues).
"""
from uuid import UUID

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Session

from .config import settings


engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_recycle=1800,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


@event.listens_for(Session, "after_begin")
def _restrict(session, transaction, connection):
    if session.info.get("system"):
        return
    connection.execute(text("SET LOCAL ROLE salon_app"))
    connection.execute(text("SELECT set_config('app.salon_id', :salon, true)"),
                       {"salon": str(session.info.get("salon_id") or "")})


def salon_session(salon_id: UUID) -> Session:
    return SessionLocal(info={"salon_id": salon_id})


def system_session() -> Session:
    return SessionLocal(info={"system": True})


def get_db():
    """No salon yet: the request's own dependencies decide it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_system_db():
    db = system_session()
    try:
        yield db
    finally:
        db.close()
