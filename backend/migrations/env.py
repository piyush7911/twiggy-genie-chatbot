from alembic import context
from app.db.models import Base
from app.settings import settings
from sqlalchemy import create_engine

engine = create_engine(settings.url(migrate=True), hide_parameters=True)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
