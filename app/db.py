"""SQLAlchemy 2 引擎与会话工厂。"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_settings

_settings = load_settings()

engine = create_engine(_settings.database_url, future=True, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def get_session() -> Iterator[Session]:
    """FastAPI 依赖：每请求一个会话，请求结束即关闭。"""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
