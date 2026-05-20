"""ORM 数据模型：ReviewTask, ReviewPage, RiskPoint。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Column, String, Integer, Float, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship

from server.models.database import Base


def _uuid():
    return str(uuid.uuid4())


def _now():
    return datetime.utcnow()


class ReviewTask(Base):
    __tablename__ = "review_tasks"

    id = Column(String, primary_key=True, default=_uuid)
    filename = Column(String, nullable=False)
    review_mode = Column(String, default="resume")  # resume | expense | document
    status = Column(String, default="pending")       # pending/running/completed/failed/cancelled
    file_path = Column(String, nullable=True)
    file_type = Column(String, nullable=True)        # docx | pdf
    document_data_json = Column(Text, nullable=True)
    report_json = Column(Text, nullable=True)
    config_json = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    progress = Column(Integer, default=0)
    progress_message = Column(String, nullable=True)
    celery_task_id = Column(String, nullable=True)
    review_time = Column(Integer, nullable=True)     # 审查耗时（秒）
    overall_score = Column(Integer, nullable=True)
    overall_risk_level = Column(String, nullable=True)  # critical | high | medium | low
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    pages = relationship("ReviewPage", back_populates="task", order_by="ReviewPage.page_index")
    risks = relationship("RiskPoint", back_populates="task", order_by="RiskPoint.id")


class ReviewPage(Base):
    __tablename__ = "review_pages"

    id = Column(String, primary_key=True, default=_uuid)
    task_id = Column(String, ForeignKey("review_tasks.id"), nullable=False)
    page_index = Column(Integer, nullable=False)
    page_image_path = Column(String, nullable=True)
    annotated_image_path = Column(String, nullable=True)
    page_score = Column(Integer, nullable=True)
    review_data_json = Column(Text, nullable=True)

    task = relationship("ReviewTask", back_populates="pages")


class RiskPoint(Base):
    __tablename__ = "risk_points"

    id = Column(String, primary_key=True, default=_uuid)
    task_id = Column(String, ForeignKey("review_tasks.id"), nullable=False)
    risk_id = Column(String, nullable=True)          # risk_001, risk_002...
    category = Column(String, nullable=True)          # critical | high | medium | low
    risk_type = Column(String, nullable=True)         # data_leak | factual_error | ...
    location_text = Column(String, nullable=True)     # 位置描述
    page_index = Column(Integer, nullable=True)
    description = Column(Text, nullable=True)
    suggestion = Column(Text, nullable=True)
    text_snippet = Column(Text, nullable=True)

    task = relationship("ReviewTask", back_populates="risks")
