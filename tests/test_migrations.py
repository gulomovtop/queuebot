from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from app.database.models import Base


def test_migration_matches_models(database_url):
    sync_url = database_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    # psycopg2 may be absent; compare through asyncpg's sync adapter instead.
    import asyncio
    from sqlalchemy.ext.asyncio import create_async_engine

    async def diff():
        engine = create_async_engine(database_url)
        async with engine.connect() as conn:
            def run(sync_conn):
                return compare_metadata(MigrationContext.configure(sync_conn), Base.metadata)
            result = await conn.run_sync(run)
        await engine.dispose()
        return result

    assert asyncio.run(diff()) == []
