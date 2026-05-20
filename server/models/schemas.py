"""Pydantic 请求/响应模型：文档审查系统。"""
from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, Field


# ── 请求模型 ──────────────────────────────────────────────

class ReviewUploadRequest(BaseModel):
    review_mode: str = Field(default="resume")


# ── 响应模型 ──────────────────────────────────────────────

class RiskPointResponse(BaseModel):
    risk_id: str | None = None
    category: str | None = None
    risk_type: str | None = None
    location_text: str | None = None
    page_index: int | None = None
    description: str | None = None
    suggestion: str | None = None
    text_snippet: str | None = None


class ReviewPageResponse(BaseModel):
    page_index: int
    page_score: int | None = None
    image_url: str | None = None
    annotated_url: str | None = None


class DimensionScore(BaseModel):
    dimension: str
    score: int
    weight: str | None = None
    comment: str | None = None


class ReviewTaskResponse(BaseModel):
    task_id: str
    filename: str
    review_mode: str
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    error: str | None = None
    progress: int = 0
    progress_message: str | None = None
    review_time: int | None = None
    overall_score: int | None = None
    overall_risk_level: str | None = None
    pages: list[ReviewPageResponse] = Field(default_factory=list)
    risk_summary: dict | None = None


class ReviewTaskListResponse(BaseModel):
    tasks: list[ReviewTaskResponse]
    total: int


class ReviewUploadResponse(BaseModel):
    task_id: str
    status: str


class ReviewReportResponse(BaseModel):
    title: str = ""
    summary: str = ""
    overall_score: int = 0
    overall_risk_level: str = "low"
    score_breakdown: list[DimensionScore] = Field(default_factory=list)
    key_findings: list[dict] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    conclusion: str = ""
    metadata: dict | None = None
    deep_analysis: dict | None = None
    interview_guide: dict | None = None


class RiskListResponse(BaseModel):
    risks: list[RiskPointResponse]
    risk_summary: dict | None = None
    overall_risk_level: str | None = None


# ── 筛选相关模型 ──────────────────────────────────────────────

class ScreeningCriteria(BaseModel):
    internship_required: str = Field(default="optional")  # required/optional
    work_experience_required: str = Field(default="optional")
    min_work_years: float = Field(default=0)
    first_degree_tier: str = Field(default="any")  # 985/211/any
    highest_degree_tier: str = Field(default="any")  # 985/211/any
    min_education: str = Field(default="")  # 大专/本科/硕士/博士
    keywords: list[str] = Field(default_factory=list)
    position_name: str | None = None


class ScreeningBatchResponse(BaseModel):
    batch_id: str
    total_files: int
    status: str


class ScreeningStatusResponse(BaseModel):
    batch_id: str
    status: str
    total_files: int
    passed_count: int
    failed_count: int
    progress: int
    progress_message: str | None = None
    screening_time: int | None = None


class ScreeningResultResponse(BaseModel):
    id: str
    filename: str
    status: str
    pass_fail: str | None = None
    screening_score: int | None = None
    screening_time: int | None = None
    fail_reasons: list[str] = Field(default_factory=list)
    extracted_data: dict | None = None
    error: str | None = None


class ScreeningResultsResponse(BaseModel):
    batch_id: str
    status: str
    results: list[ScreeningResultResponse]
    passed_count: int
    failed_count: int


class ScreeningConfirmRequest(BaseModel):
    result_ids: list[str] | None = None  # None = all passed


class ScreeningConfirmResponse(BaseModel):
    confirmed_count: int


# ── 人才库相关模型 ──────────────────────────────────────────

class TalentPoolEntry(BaseModel):
    name: str
    contact: str | None = None
    email: str | None = None
    phone: str | None = None
    education: str | None = None
    university: str | None = None
    university_tier: str | None = None
    major: str | None = None
    first_degree_university: str | None = None
    first_degree_tier: str | None = None
    first_degree_major: str | None = None
    first_degree: str | None = None
    highest_degree_university: str | None = None
    highest_degree_tier: str | None = None
    highest_degree: str | None = None
    has_internship: str | None = None
    internship_details: str | None = None
    has_work_experience: str | None = None
    work_experience_details: str | None = None
    work_years: float | None = None
    company_names: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None


class TalentPoolUpdateRequest(BaseModel):
    tags: list[str] | None = None
    notes: str | None = None


class TalentPoolResponse(BaseModel):
    id: str
    name: str
    contact: str | None = None
    email: str | None = None
    phone: str | None = None
    education: str | None = None
    university: str | None = None
    university_tier: str | None = None
    major: str | None = None
    first_degree_university: str | None = None
    first_degree_tier: str | None = None
    first_degree_major: str | None = None
    first_degree: str | None = None
    highest_degree_university: str | None = None
    highest_degree_tier: str | None = None
    highest_degree: str | None = None
    has_internship: str | None = None
    has_work_experience: str | None = None
    work_years: float | None = None
    company_names: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    screening_score: int | None = None
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None
    source: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TalentPoolListResponse(BaseModel):
    candidates: list[TalentPoolResponse]
    total: int


# ── 岗位模板相关模型 ──────────────────────────────────────────

class PositionTemplateRequest(BaseModel):
    name: str
    description: str = ""
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    min_education: str = ""
    min_work_years: float = 0
    keywords: list[str] = Field(default_factory=list)


class PositionTemplateResponse(BaseModel):
    name: str
    description: str = ""
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    min_education: str = ""
    min_work_years: float = 0
    keywords: list[str] = Field(default_factory=list)
    is_custom: bool = False
