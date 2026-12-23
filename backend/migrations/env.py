"""Alembic environment. The app passes its own live connection in, so migrations run on whatever
database the app is configured for (SQLite locally, Postgres in production)."""
from alembic import context

config = context.config
connection = config.attributes.get("connection")

if connection is None:  # used when you run the alembic CLI by hand: DATABASE_URL must be set
    from sqlalchemy import create_engine
    from backend.core.config import DATABASE_URL as url  # same normalization as the app
    connection = create_engine(url).connect()

context.configure(connection=connection, target_metadata=None)
with context.begin_transaction():
    context.run_migrations()
