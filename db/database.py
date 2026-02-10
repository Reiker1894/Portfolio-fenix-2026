from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session

from core.config import DB_PATH


def get_engine(db_path: str = DB_PATH) -> Engine:
    # SQLite connection string
    url = f"sqlite:///{db_path}"
    engine = create_engine(url, future=True)
    return engine


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=get_engine(), future=True)


def get_session() -> Session:
    return SessionLocal()

