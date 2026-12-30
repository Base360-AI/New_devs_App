import logging
from collections.abc import AsyncIterator

from asyncpg import PostgresError
from fastapi import HTTPException
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ..config import settings

logger = logging.getLogger(__name__)

# One async pool per worker. Connections are opened on first use.
engine = create_async_engine(
    make_url(settings.database_url).set(drivername="postgresql+asyncpg"),
    pool_size=settings.database_pool_size,
    max_overflow=settings.database_max_overflow,
    pool_timeout=settings.database_pool_timeout,
    pool_recycle=settings.database_pool_recycle,
    pool_pre_ping=True,
)
session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_db_session() -> AsyncIterator[AsyncSession]:
    try:
        async with session_factory() as session:
            yield session
    except (SQLAlchemyError, PostgresError, OSError) as exc:
        # Connection failures must never be presented as zero revenue.
        logger.error("Dashboard database unavailable (%s)", type(exc).__name__)
        raise HTTPException(503, "Revenue data is temporarily unavailable") from exc
