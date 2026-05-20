"""数据库引擎和会话管理。"""
from __future__ import annotations

import os

from sqlalchemy import create_engine, text, inspect
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./review_agent.db")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def init_db():
    """创建所有数据表，并自动迁移新增列。"""
    from server.models.task import ReviewTask, ReviewPage, RiskPoint  # noqa: F401
    from server.models.screening import ScreeningBatch, ScreeningResult, TalentPool  # noqa: F401
    Base.metadata.create_all(bind=engine)

    # 自动迁移：为已有表添加新列
    new_columns = {
        "review_tasks": [
            ("file_type", "TEXT"),
            ("overall_score", "INTEGER"),
            ("overall_risk_level", "TEXT"),
            ("review_time", "INTEGER"),
        ],
        "screening_batches": [
            ("screening_time", "INTEGER"),
        ],
        "screening_results": [
            ("screening_result_json", "TEXT"),
            ("screening_time", "INTEGER"),
            ("talent_pool_id", "TEXT"),
        ],
        "talent_pool": [
            ("major", "TEXT"),
            ("email", "TEXT"),
            ("phone", "TEXT"),
            ("first_degree_university", "TEXT"),
            ("first_degree_tier", "TEXT"),
            ("first_degree_major", "TEXT"),
            ("first_degree", "TEXT"),
            ("highest_degree_university", "TEXT"),
            ("highest_degree_tier", "TEXT"),
            ("highest_degree", "TEXT"),
        ],
    }
    with engine.connect() as conn:
        for table_name, columns in new_columns.items():
            try:
                existing = {col["name"] for col in inspect(engine).get_columns(table_name)}
            except Exception:
                continue
            for col_name, col_type in columns:
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"))
        conn.commit()


def get_db():
    """FastAPI 依赖注入：获取数据库会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
