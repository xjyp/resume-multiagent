"""ORM 数据模型：ScreeningBatch, ScreeningResult, TalentPool。"""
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


class ScreeningBatch(Base):
    __tablename__ = "screening_batches"

    id = Column(String, primary_key=True, default=_uuid)
    status = Column(String, default="pending")  # pending/running/completed/failed
    total_files = Column(Integer, default=0)
    passed_count = Column(Integer, default=0)
    failed_count = Column(Integer, default=0)
    criteria_json = Column(Text, nullable=False)
    error = Column(Text, nullable=True)
    progress = Column(Integer, default=0)
    progress_message = Column(String, nullable=True)
    screening_time = Column(Integer, nullable=True)  # 批次总筛选耗时（秒）
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    results = relationship("ScreeningResult", back_populates="batch", order_by="ScreeningResult.created_at")


class ScreeningResult(Base):
    __tablename__ = "screening_results"

    id = Column(String, primary_key=True, default=_uuid)
    batch_id = Column(String, ForeignKey("screening_batches.id"), nullable=False)
    filename = Column(String, nullable=False)
    file_path = Column(String, nullable=True)
    status = Column(String, default="pending")  # pending/processing/pass/fail/error
    extracted_data_json = Column(Text, nullable=True)
    screening_score = Column(Integer, nullable=True)
    pass_fail = Column(String, nullable=True)  # pass/fail
    fail_reasons_json = Column(Text, nullable=True)
    screening_result_json = Column(Text, nullable=True)
    screening_time = Column(Integer, nullable=True)  # 单份简历筛选耗时（秒）
    error = Column(Text, nullable=True)
    talent_pool_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    batch = relationship("ScreeningBatch", back_populates="results")


class TalentPool(Base):
    __tablename__ = "talent_pool"

    id = Column(String, primary_key=True, default=_uuid)
    name = Column(String, nullable=False)
    contact = Column(String, nullable=True)
    email = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    education = Column(String, nullable=True)
    university = Column(String, nullable=True)
    university_tier = Column(String, nullable=True)  # 985/211/普通/海外（兼容旧字段，取最高学历）
    major = Column(String, nullable=True)
    first_degree_university = Column(String, nullable=True)
    first_degree_tier = Column(String, nullable=True)  # 第一学历院校层次
    first_degree_major = Column(String, nullable=True)
    first_degree = Column(String, nullable=True)  # 第一学历(大专/本科)
    highest_degree_university = Column(String, nullable=True)
    highest_degree_tier = Column(String, nullable=True)  # 最高学历院校层次
    highest_degree = Column(String, nullable=True)  # 最高学历(大专/本科/硕士/博士)
    has_internship = Column(String, nullable=True)  # yes/no
    internship_details = Column(Text, nullable=True)
    has_work_experience = Column(String, nullable=True)  # yes/no
    work_experience_details = Column(Text, nullable=True)
    work_years = Column(Float, nullable=True)
    company_names = Column(Text, nullable=True)  # JSON list
    skills = Column(Text, nullable=True)  # JSON list
    resume_file_path = Column(String, nullable=True)
    screening_score = Column(Integer, nullable=True)
    screening_batch_id = Column(String, nullable=True)
    tags = Column(Text, nullable=True)  # JSON list
    notes = Column(Text, nullable=True)
    source = Column(String, default="screening")  # screening/manual
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)
