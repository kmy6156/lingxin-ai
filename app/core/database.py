from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
engine_kwargs = {
    # pool_pre_ping 避免 MySQL 长连接空闲后失效导致首个请求报错。
    "pool_pre_ping": True,
    "pool_recycle": 3600,
}
if settings.database_url.startswith("sqlite"):
    # 测试 harness 使用 SQLite，同一进程多线程访问时需要关闭线程检查。
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(
    settings.database_url,
    **engine_kwargs,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    # FastAPI 依赖：每个请求创建一个 Session，请求结束后确保关闭连接。
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def session_scope() -> Session:
    # 给非 FastAPI 场景使用，例如后台线程、MCP 工具或脚本。
    return SessionLocal()
