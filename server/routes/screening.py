"""批量简历筛选 API 路由。"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.orm import Session

from server.models.database import get_db
from server.models.screening import ScreeningBatch, ScreeningResult
from server.models.schemas import (
    ScreeningBatchResponse,
    ScreeningStatusResponse,
    ScreeningResultsResponse,
    ScreeningResultResponse,
    ScreeningConfirmRequest,
    ScreeningConfirmResponse,
    PositionTemplateRequest,
    PositionTemplateResponse,
)

logger = logging.getLogger(__name__)

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)

_redis_available = False
try:
    import redis
    _r = redis.Redis(host="localhost", port=6379, socket_connect_timeout=1)
    _r.ping()
    _redis_available = True
    _r.close()
except Exception:
    pass

router = APIRouter(prefix="/api/screening", tags=["screening"])

ACCEPT_EXTENSIONS = {".docx", ".pdf"}


def _load_positions() -> list[dict]:
    """加载内置(YAML) + 自定义(JSON)岗位模板。自定义同名会覆盖内置。"""
    yaml_path = os.path.join(_PROJECT_ROOT, "positions.yaml")
    json_path = os.path.join(_PROJECT_ROOT, "custom_positions.json")

    built_in: dict[str, dict] = {}
    if os.path.exists(yaml_path):
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        for p in data.get("positions", []):
            p["is_custom"] = False
            built_in[p["name"]] = p

    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            customs = json.load(f)
        for p in customs:
            p.setdefault("is_custom", True)
            built_in[p["name"]] = p  # custom overrides built-in

    return list(built_in.values())


def _merge_position_criteria(criteria: dict) -> dict:
    """如果 criteria 含 position_name，合并岗位模板条件。用户手动设置优先。"""
    name = criteria.get("position_name")
    if not name:
        return criteria
    pos = next((p for p in _load_positions() if p["name"] == name), None)
    if not pos:
        return criteria
    merged = dict(criteria)
    merged["position_description"] = pos.get("description", "")
    merged["required_skills"] = pos.get("required_skills", [])
    merged["preferred_skills"] = pos.get("preferred_skills", [])
    if not merged.get("min_education") and pos.get("min_education"):
        merged["min_education"] = pos["min_education"]
    if not merged.get("min_work_years") and pos.get("min_work_years"):
        merged["min_work_years"] = pos["min_work_years"]
    existing_kw = merged.get("keywords", [])
    pos_kw = pos.get("keywords", [])
    merged["keywords"] = list(set(existing_kw + pos_kw))
    return merged


@router.get("/positions")
def list_positions():
    """获取所有岗位模板（内置 + 自定义）。"""
    positions = _load_positions()
    return {"positions": [PositionTemplateResponse(**p) for p in positions]}


@router.post("/positions", response_model=PositionTemplateResponse)
def create_position(req: PositionTemplateRequest):
    """创建自定义岗位模板。"""
    positions = _load_positions()
    if any(p["name"] == req.name for p in positions):
        raise HTTPException(status_code=400, detail=f"岗位 \"{req.name}\" 已存在")

    new_pos = req.model_dump()
    new_pos["is_custom"] = True
    json_path = os.path.join(_PROJECT_ROOT, "custom_positions.json")
    customs = []
    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            customs = json.load(f)
    customs.append(new_pos)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(customs, f, ensure_ascii=False, indent=2)

    return PositionTemplateResponse(**new_pos)


@router.put("/positions/{name}", response_model=PositionTemplateResponse)
def update_position(name: str, req: PositionTemplateRequest):
    """更新岗位模板（内置岗位的修改保存在 custom_positions.json）。"""
    positions = _load_positions()
    existing = next((p for p in positions if p["name"] == name), None)
    if not existing:
        raise HTTPException(status_code=404, detail=f"岗位 \"{name}\" 不存在")

    # 如果改名后与其他岗位重名（非自身），拒绝
    if req.name != name and any(p["name"] == req.name for p in positions):
        raise HTTPException(status_code=400, detail=f"岗位 \"{req.name}\" 已存在")

    updated = req.model_dump()
    updated["is_custom"] = True

    json_path = os.path.join(_PROJECT_ROOT, "custom_positions.json")

    # 读取已有自定义列表
    customs: list[dict] = []
    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            customs = json.load(f)

    # 替换或追加
    found = False
    for i, c in enumerate(customs):
        if c["name"] == name:
            customs[i] = updated
            found = True
            break
    if not found:
        customs.append(updated)

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(customs, f, ensure_ascii=False, indent=2)

    return PositionTemplateResponse(**updated)


@router.delete("/positions/{name}")
def delete_position(name: str):
    """删除自定义岗位模板（内置岗位不可删除）。"""
    positions = _load_positions()
    existing = next((p for p in positions if p["name"] == name), None)
    if not existing:
        raise HTTPException(status_code=404, detail=f"岗位 \"{name}\" 不存在")
    if not existing.get("is_custom"):
        raise HTTPException(status_code=400, detail="内置岗位不可删除")

    json_path = os.path.join(_PROJECT_ROOT, "custom_positions.json")
    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            customs = json.load(f)
        customs = [c for c in customs if c["name"] != name]
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(customs, f, ensure_ascii=False, indent=2)

    return {"detail": f"岗位 \"{name}\" 已删除"}


@router.post("/batch-upload", response_model=ScreeningBatchResponse)
async def batch_upload(
    files: list[UploadFile] = File(...),
    criteria: str = Form(default="{}"),
    db: Session = Depends(get_db),
):
    """批量上传简历并启动筛选。"""
    if not files:
        raise HTTPException(status_code=400, detail="请选择文件")

    # 解析筛选条件
    try:
        criteria_dict = json.loads(criteria) if criteria else {}
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="筛选条件 JSON 格式错误")

    # 合并岗位模板条件（如果指定了 position_name）
    criteria_dict = _merge_position_criteria(criteria_dict)

    # 验证文件
    valid_files = []
    for f in files:
        if not f.filename:
            continue
        ext = os.path.splitext(f.filename)[1].lower()
        if ext in ACCEPT_EXTENSIONS:
            valid_files.append(f)

    if not valid_files:
        raise HTTPException(status_code=400, detail="没有有效的简历文件（仅支持 .docx 和 .pdf）")

    # 创建批次
    batch = ScreeningBatch(
        status="pending",
        total_files=len(valid_files),
        criteria_json=json.dumps(criteria_dict, ensure_ascii=False),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)

    # 保存文件 + 创建结果记录
    batch_dir = os.path.join(
        os.path.dirname(__file__), "..", "..", "output", "screening", batch.id
    )
    os.makedirs(batch_dir, exist_ok=True)

    for f in valid_files:
        content = await f.read()
        ext = os.path.splitext(f.filename)[1].lower()
        safe_name = f.filename[:200]
        file_path = os.path.join(batch_dir, f"{len(os.listdir(batch_dir))}{ext}")

        with open(file_path, "wb") as out:
            out.write(content)

        result = ScreeningResult(
            batch_id=batch.id,
            filename=safe_name,
            file_path=file_path,
            status="pending",
        )
        db.add(result)

    db.commit()

    # 启动异步任务
    if _redis_available:
        from server.services.screening_tasks import screening_batch_task
        screening_batch_task.delay(batch.id)
    else:
        from server.services.screening_tasks import screening_batch_task as _task_func
        logger.info(f"[同步筛选] batch={batch.id}, files={len(valid_files)}")
        thread = threading.Thread(target=_task_func, args=(batch.id,))
        thread.daemon = True
        thread.start()

    return ScreeningBatchResponse(
        batch_id=batch.id,
        total_files=batch.total_files,
        status=batch.status,
    )


@router.get("/{batch_id}/status", response_model=ScreeningStatusResponse)
def get_screening_status(batch_id: str, db: Session = Depends(get_db)):
    """查询批次筛选状态。"""
    batch = db.query(ScreeningBatch).filter(ScreeningBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="筛选批次不存在")
    return ScreeningStatusResponse(
        batch_id=batch.id,
        status=batch.status,
        total_files=batch.total_files,
        passed_count=batch.passed_count,
        failed_count=batch.failed_count,
        progress=batch.progress or 0,
        progress_message=batch.progress_message,
        screening_time=batch.screening_time,
    )


@router.post("/{batch_id}/cancel")
def cancel_screening(batch_id: str, db: Session = Depends(get_db)):
    """取消正在进行的筛选任务。"""
    batch = db.query(ScreeningBatch).filter(ScreeningBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="筛选批次不存在")
    if batch.status not in ("pending", "running"):
        raise HTTPException(status_code=400, detail="只能取消等待中或筛选中的任务")
    batch.status = "cancelled"
    batch.progress_message = "用户已取消"
    db.commit()
    return {"batch_id": batch_id, "status": "cancelled"}


@router.get("/{batch_id}/results", response_model=ScreeningResultsResponse)
def get_screening_results(batch_id: str, db: Session = Depends(get_db)):
    """获取批次筛选结果。"""
    batch = db.query(ScreeningBatch).filter(ScreeningBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="筛选批次不存在")

    results = (
        db.query(ScreeningResult)
        .filter(ScreeningResult.batch_id == batch_id)
        .order_by(ScreeningResult.created_at)
        .all()
    )

    response_results = []
    for r in results:
        extracted = None
        if r.extracted_data_json:
            try:
                extracted = json.loads(r.extracted_data_json)
            except Exception:
                pass

        fail_reasons = []
        if r.fail_reasons_json:
            try:
                fail_reasons = json.loads(r.fail_reasons_json)
            except Exception:
                pass

        response_results.append(ScreeningResultResponse(
            id=r.id,
            filename=r.filename,
            status=r.status or "pending",
            pass_fail=r.pass_fail,
            screening_score=r.screening_score,
            screening_time=r.screening_time,
            fail_reasons=fail_reasons,
            extracted_data=extracted,
            error=r.error,
        ))

    return ScreeningResultsResponse(
        batch_id=batch.id,
        status=batch.status,
        results=response_results,
        passed_count=batch.passed_count,
        failed_count=batch.failed_count,
    )


@router.post("/{batch_id}/confirm", response_model=ScreeningConfirmResponse)
def confirm_screening(
    batch_id: str,
    req: ScreeningConfirmRequest,
    db: Session = Depends(get_db),
):
    """将通过筛选的候选人加入人才库。"""
    from server.models.screening import TalentPool

    batch = db.query(ScreeningBatch).filter(ScreeningBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="筛选批次不存在")

    # 查找通过的结果
    query = db.query(ScreeningResult).filter(
        ScreeningResult.batch_id == batch_id,
        ScreeningResult.pass_fail == "pass",
    )
    if req.result_ids:
        query = query.filter(ScreeningResult.id.in_(req.result_ids))

    passed_results = query.all()
    confirmed_count = 0

    # 读取批次岗位信息用于自动打标签
    batch_criteria = {}
    try:
        batch_criteria = json.loads(batch.criteria_json) if batch.criteria_json else {}
    except Exception:
        pass
    position_name = batch_criteria.get("position_name")

    for r in passed_results:
        # 检查是否已入库
        if r.talent_pool_id:
            continue

        extracted = {}
        if r.extracted_data_json:
            try:
                extracted = json.loads(r.extracted_data_json)
            except Exception:
                pass

        contact = extracted.get("contact", {})
        company_names = extracted.get("company_names", [])
        skills = extracted.get("skills", [])

        candidate = TalentPool(
            name=extracted.get("name", "未知"),
            contact=contact.get("other", ""),
            email=contact.get("email", ""),
            phone=contact.get("phone", ""),
            education=extracted.get("highest_education", ""),
            university=extracted.get("highest_degree", {}).get("university", "")
                or (extracted.get("education", [{}])[0].get("university", "") if extracted.get("education") else ""),
            university_tier=extracted.get("highest_degree_tier", ""),
            major=extracted.get("highest_degree", {}).get("major", "")
                or (extracted.get("education", [{}])[0].get("major", "") if extracted.get("education") else ""),
            first_degree_university=extracted.get("first_degree", {}).get("university", ""),
            first_degree_tier=extracted.get("first_degree_tier", ""),
            first_degree_major=extracted.get("first_degree", {}).get("major", ""),
            first_degree=extracted.get("first_degree", {}).get("degree", ""),
            highest_degree_university=extracted.get("highest_degree", {}).get("university", ""),
            highest_degree_tier=extracted.get("highest_degree_tier", ""),
            highest_degree=extracted.get("highest_education", ""),
            has_internship=extracted.get("has_internship", "no"),
            internship_details=json.dumps(
                extracted.get("internship_experience", []), ensure_ascii=False
            ),
            has_work_experience=extracted.get("has_work_experience", "no"),
            work_experience_details=json.dumps(
                extracted.get("work_experience", []), ensure_ascii=False
            ),
            work_years=extracted.get("work_years", 0),
            company_names=json.dumps(company_names, ensure_ascii=False),
            skills=json.dumps(skills, ensure_ascii=False),
            resume_file_path=r.file_path,
            screening_score=r.screening_score,
            screening_batch_id=batch_id,
            source="screening",
            tags=json.dumps([position_name], ensure_ascii=False) if position_name else None,
        )
        db.add(candidate)
        db.flush()

        r.talent_pool_id = candidate.id
        confirmed_count += 1

    db.commit()
    return ScreeningConfirmResponse(confirmed_count=confirmed_count)
