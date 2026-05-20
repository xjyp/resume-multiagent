"""人才库 API 路由。"""
from __future__ import annotations

import csv
import io
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from server.models.database import get_db
from server.models.screening import TalentPool
from server.models.schemas import (
    TalentPoolResponse,
    TalentPoolListResponse,
    TalentPoolUpdateRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/talent-pool", tags=["talent-pool"])


@router.get("", response_model=TalentPoolListResponse)
def list_talent_pool(
    keyword: str = "",
    university_tier: str = "",
    first_degree_tier: str = "",
    highest_degree_tier: str = "",
    min_education: str = "",
    min_work_years: float = 0,
    has_internship: str = "",
    has_work_experience: str = "",
    tag: str = "",
    skip: int = 0,
    limit: int = 20,
    db: Session = Depends(get_db),
):
    """列出/搜索人才库。"""
    query = db.query(TalentPool)

    if keyword:
        query = query.filter(
            (TalentPool.name.contains(keyword))
            | (TalentPool.university.contains(keyword))
            | (TalentPool.skills.contains(keyword))
            | (TalentPool.notes.contains(keyword))
        )

    if university_tier:
        query = query.filter(TalentPool.university_tier == university_tier)

    if first_degree_tier:
        query = query.filter(TalentPool.first_degree_tier == first_degree_tier)

    if highest_degree_tier:
        query = query.filter(TalentPool.highest_degree_tier == highest_degree_tier)

    if min_education:
        edu_order = {"大专": 1, "本科": 2, "硕士": 3, "博士": 4}
        min_level = edu_order.get(min_education, 0)
        if min_level > 0:
            query = query.filter(TalentPool.education.in_(
                [k for k, v in edu_order.items() if v >= min_level]
            ))

    if min_work_years > 0:
        query = query.filter(TalentPool.work_years >= min_work_years)

    if has_internship:
        query = query.filter(TalentPool.has_internship == has_internship)

    if has_work_experience:
        query = query.filter(TalentPool.has_work_experience == has_work_experience)

    if tag:
        query = query.filter(TalentPool.tags.contains(f'"{tag}"'))

    total = query.count()
    candidates = (
        query.order_by(TalentPool.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    return TalentPoolListResponse(
        candidates=[_to_response(c) for c in candidates],
        total=total,
    )


@router.get("/export")
def export_talent_pool(
    format: str = "csv",
    keyword: str = "",
    university_tier: str = "",
    db: Session = Depends(get_db),
):
    """导出人才库。"""
    query = db.query(TalentPool)

    if keyword:
        query = query.filter(
            (TalentPool.name.contains(keyword))
            | (TalentPool.university.contains(keyword))
        )
    if university_tier:
        query = query.filter(TalentPool.university_tier == university_tier)

    candidates = query.order_by(TalentPool.created_at.desc()).all()

    if format == "json":
        data = [_to_response(c).model_dump() for c in candidates]
        buf = io.BytesIO(json.dumps(data, ensure_ascii=False, indent=2, default=str).encode("utf-8-sig"))
        return StreamingResponse(
            buf,
            media_type="application/json",
            headers={"Content-Disposition": "attachment; filename=talent_pool.json"},
        )

    # CSV
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "姓名", "联系方式", "邮箱", "电话", "最高学历",
        "第一学历院校", "第一学历层次", "第一学历专业", "第一学历",
        "最高学历院校", "最高学历层次", "最高学历",
        "有实习", "有工作经历", "工作年限", "技能", "评分", "标签", "备注", "来源", "创建时间",
    ])
    for c in candidates:
        tags = _parse_json_list(c.tags)
        skills = _parse_json_list(c.skills)
        writer.writerow([
            c.name, c.contact, c.email, c.phone, c.education,
            c.first_degree_university, c.first_degree_tier, c.first_degree_major, c.first_degree,
            c.highest_degree_university, c.highest_degree_tier, c.highest_degree,
            c.has_internship, c.has_work_experience, c.work_years,
            ", ".join(skills), c.screening_score,
            ", ".join(tags), c.notes, c.source, c.created_at,
        ])

    buf = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=talent_pool.csv"},
    )


@router.get("/{candidate_id}", response_model=TalentPoolResponse)
def get_candidate(candidate_id: str, db: Session = Depends(get_db)):
    """获取候选人详情。"""
    candidate = db.query(TalentPool).filter(TalentPool.id == candidate_id).first()
    if not candidate:
        raise HTTPException(status_code=404, detail="候选人不存在")
    return _to_response(candidate)


@router.put("/{candidate_id}", response_model=TalentPoolResponse)
def update_candidate(
    candidate_id: str,
    req: TalentPoolUpdateRequest,
    db: Session = Depends(get_db),
):
    """更新候选人标签或备注。"""
    candidate = db.query(TalentPool).filter(TalentPool.id == candidate_id).first()
    if not candidate:
        raise HTTPException(status_code=404, detail="候选人不存在")

    if req.tags is not None:
        candidate.tags = json.dumps(req.tags, ensure_ascii=False)
    if req.notes is not None:
        candidate.notes = req.notes

    db.commit()
    db.refresh(candidate)
    return _to_response(candidate)


@router.delete("/{candidate_id}")
def delete_candidate(candidate_id: str, db: Session = Depends(get_db)):
    """移除候选人。"""
    candidate = db.query(TalentPool).filter(TalentPool.id == candidate_id).first()
    if not candidate:
        raise HTTPException(status_code=404, detail="候选人不存在")
    db.delete(candidate)
    db.commit()
    return {"detail": "已移除", "id": candidate_id}


def _to_response(c: TalentPool) -> TalentPoolResponse:
    return TalentPoolResponse(
        id=c.id,
        name=c.name,
        contact=c.contact,
        email=c.email,
        phone=c.phone,
        education=c.education,
        university=c.university,
        university_tier=c.university_tier,
        major=c.major,
        first_degree_university=c.first_degree_university,
        first_degree_tier=c.first_degree_tier,
        first_degree_major=c.first_degree_major,
        first_degree=c.first_degree,
        highest_degree_university=c.highest_degree_university,
        highest_degree_tier=c.highest_degree_tier,
        highest_degree=c.highest_degree,
        has_internship=c.has_internship,
        has_work_experience=c.has_work_experience,
        work_years=c.work_years,
        company_names=_parse_json_list(c.company_names),
        skills=_parse_json_list(c.skills),
        screening_score=c.screening_score,
        tags=_parse_json_list(c.tags),
        notes=c.notes,
        source=c.source,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


def _parse_json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        result = json.loads(value)
        return result if isinstance(result, list) else []
    except (json.JSONDecodeError, TypeError):
        return []
