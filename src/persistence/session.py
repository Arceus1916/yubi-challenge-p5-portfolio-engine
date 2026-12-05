"""Database engine, session factory, and nested-safe transaction helpers."""

import threading
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from src.core.config import get_settings


def build_engine(database_url: str | None = None) -> Engine:
    """Create a configured SQLAlchemy engine."""
    settings = get_settings()
    url = database_url or settings.database_url
    kwargs: dict = {"pool_pre_ping": True}
    if not url.startswith("sqlite"):
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_max_overflow
        return create_engine(url, **kwargs)

    kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15}
    eng = create_engine(url, **kwargs)
    is_file = ":memory:" not in url

    @event.listens_for(eng, "connect")
    def _configure_sqlite(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        if is_file:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    return eng


_init_lock = threading.RLock()
_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Return lazily initialized singleton Engine in a thread-safe manner."""
    global _engine
    if _engine is None:
        with _init_lock:
            if _engine is None:
                _engine = build_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return lazily initialized sessionmaker in a thread-safe manner."""
    global _session_factory
    if _session_factory is None:
        engine = get_engine()
        with _init_lock:
            if _session_factory is None:
                _session_factory = sessionmaker(
                    bind=engine,
                    autoflush=False,
                    autocommit=False,
                    expire_on_commit=False,
                )
    return _session_factory


def dispose_engine() -> None:
    """Dispose the global SQLAlchemy engine and reset session factory."""
    global _engine, _session_factory
    with _init_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def transaction_scope(session: Session) -> Generator[Session, None, None]:
    """Execute database work atomically; nested calls use savepoints."""
    depth = int(session.info.get("_tx_scope_depth", 0))
    session.info["_tx_scope_depth"] = depth + 1
    try:
        if depth > 0:
            with session.begin_nested():
                yield session
        else:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
    finally:
        session.info["_tx_scope_depth"] = depth


def check_database_health(session: Session) -> bool:
    """Verify database connectivity via lightweight query."""
    session.execute(text("SELECT 1"))
    return True
