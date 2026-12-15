from contextlib import asynccontextmanager
import logging
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import AsyncAdaptedQueuePool

from ..config import settings

logger = logging.getLogger(__name__)


def _as_asyncpg_url(database_url: str) -> str:
    """Normalize a PostgreSQL URL so SQLAlchemy uses the asyncpg driver."""
    if database_url.startswith("postgresql+asyncpg://"):
        return database_url
    if database_url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + database_url[len("postgresql://"):]
    if database_url.startswith("postgres://"):
        return "postgresql+asyncpg://" + database_url[len("postgres://"):]
    return database_url


class DatabasePool:
    def __init__(self):
        self.engine = None
        self.session_factory = None

    async def initialize(self):
        """Initialize database connection pool"""
        if self.session_factory is not None:
            return
        try:
            # Prefer the configured DATABASE_URL (used by docker-compose and
            # production). Fall back to the legacy Supabase DB fields only if
            # they are explicitly present in settings.
            database_url = getattr(settings, "database_url", None)
            if not database_url:
                database_url = (
                    f"postgresql://{settings.supabase_db_user}:{settings.supabase_db_password}"
                    f"@{settings.supabase_db_host}:{settings.supabase_db_port}/{settings.supabase_db_name}"
                )

            engine = create_async_engine(
                _as_asyncpg_url(database_url),
                poolclass=AsyncAdaptedQueuePool,
                pool_size=getattr(settings, "database_pool_size", 20),
                max_overflow=getattr(settings, "database_max_overflow", 30),
                pool_pre_ping=True,  # Validate connections
                pool_recycle=getattr(settings, "database_pool_recycle", 3600),
                echo=False,
            )

            self.engine = engine
            self.session_factory = async_sessionmaker(
                bind=engine,
                class_=AsyncSession,
                expire_on_commit=False,
            )

            logger.info("✅ Database connection pool initialized")

        except Exception as e:
            logger.error(f"❌ Database pool initialization failed: {e}")
            self.engine = None
            self.session_factory = None

    async def close(self):
        """Close database connections"""
        if self.engine:
            await self.engine.dispose()
        self.engine = None
        self.session_factory = None

    @asynccontextmanager
    async def get_session(self) -> AsyncIterator[AsyncSession]:
        """Yield a database session from the pool as an async context manager."""
        if not self.session_factory:
            raise Exception("Database pool not initialized")
        async with self.session_factory() as session:
            yield session


# Global database pool instance
db_pool = DatabasePool()


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Dependency to get database session"""
    async with db_pool.get_session() as session:
        yield session
