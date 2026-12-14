from alembic import context
from sqlalchemy import create_engine, text

from app.config import settings

engine = create_engine(settings.database_url)
with engine.connect() as connection:
    # Replicas starting together must not migrate at the same time.
    connection.execute(text("SELECT pg_advisory_lock(727001)"))
    connection.commit()
    try:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
    finally:
        connection.execute(text("SELECT pg_advisory_unlock(727001)"))
        connection.commit()
