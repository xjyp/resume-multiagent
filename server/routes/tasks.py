"""任务 API 路由：上传文档、查询状态、下载报告。"""
from __future__ import annotations

import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from server.models.database import get_db
from server.models.task import ReviewTask, ReviewPage, RiskPoint
from server.models.schemas import (
    ReviewTaskResponse, ReviewTaskListResponse,
    ReviewPageResponse, ReviewUploadResponse,
)

logger = logging.getLogger(__name__)

# 检测 Redis 是否可用
_redis_available = False
try:
    import redis
    _r = redis.Redis(host="localhost", port=6379, socket_connect_timeout=1)
    _r.ping()
    _redis_available = True
    _r.close()
except Exception:
    pass

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

ACCEPT_EXTENSIONS = {".docx", ".pdf"}


@router.post("/upload", response_model=ReviewUploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """上传文档文件进行审查。"""
    if not file.filename:
        raise HTTPException(status_code=400, detail="请选择文件")

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ACCEPT_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件格式: {ext}，仅支持 {', '.join(ACCEPT_EXTENSIONS)}",
        )

    content = await file.read()
    if len(content) < 100:
        raise HTTPException(status_code=400, detail="文件过小，可能不是有效文档")

    # 加载配置
    import yaml
    config_path = os.path.join(os.path.dirname(__file__), "..", "..", "config.yaml")
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    # 创建任务记录
    filename = file.filename[:200]
    task = ReviewTask(
        filename=filename,
        review_mode="resume",
        status="pending",
        file_type=ext.lstrip("."),
        config_json=json.dumps(config, ensure_ascii=False),
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    # 保存文件
    task_dir = os.path.join(os.path.dirname(__file__), "..", "..", "output", task.id)
    os.makedirs(task_dir, exist_ok=True)
    file_path = os.path.join(task_dir, f"uploaded{ext}")
    with open(file_path, "wb") as f:
        f.write(content)

    task.file_path = file_path
    db.commit()

    # 异步执行审查
    if _redis_available:
        from server.services.celery_tasks import review_document_task
        result = review_document_task.delay(task.id, file_path, "resume")
        task.celery_task_id = result.id
        db.commit()
    else:
        import threading
        from server.services.celery_tasks import review_document_task as _task_func
        logger.info(f"[同步审查] task={task.id}")
        thread = threading.Thread(
            target=_task_func,
            args=(task.id, file_path, "resume"),
        )
        thread.daemon = True
        thread.start()

    return ReviewUploadResponse(task_id=task.id, status=task.status)


@router.get("", response_model=ReviewTaskListResponse)
def list_tasks(skip: int = 0, limit: int = 20, db: Session = Depends(get_db)):
    """列出所有审查任务。"""
    tasks = db.query(ReviewTask).order_by(ReviewTask.created_at.desc()).offset(skip).limit(limit).all()
    total = db.query(ReviewTask).count()
    return ReviewTaskListResponse(
        tasks=[_task_to_response(t) for t in tasks],
        total=total,
    )


@router.get("/{task_id}", response_model=ReviewTaskResponse)
def get_task(task_id: str, db: Session = Depends(get_db)):
    """查询任务状态。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return _task_to_response(task)


@router.get("/{task_id}/download")
def download_report(task_id: str, db: Session = Depends(get_db)):
    """下载审查报告（JSON 格式）。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task or not task.report_json:
        raise HTTPException(status_code=404, detail="报告尚未生成")
    import tempfile
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".json", mode="w", encoding="utf-8")
    tmp.write(task.report_json)
    tmp.close()
    return FileResponse(
        tmp.name,
        media_type="application/json",
        filename=f"review_report_{task_id[:8]}.json",
    )


@router.get("/{task_id}/download-annotated")
def download_annotated(task_id: str, db: Session = Depends(get_db)):
    """下载带风险标注的页面图片（ZIP 格式）。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    pages = db.query(ReviewPage).filter(ReviewPage.task_id == task_id).all()
    annotated = [p.annotated_image_path for p in pages if p.annotated_image_path and os.path.exists(p.annotated_image_path)]
    if not annotated:
        # 降级到原始页面图片
        annotated = [p.page_image_path for p in pages if p.page_image_path and os.path.exists(p.page_image_path)]
    if not annotated:
        raise HTTPException(status_code=404, detail="标注图片尚未生成")

    import zipfile
    import tempfile
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    with zipfile.ZipFile(tmp.name, "w") as zf:
        for img_path in annotated:
            zf.write(img_path, os.path.basename(img_path))

    return FileResponse(
        tmp.name,
        media_type="application/zip",
        filename=f"annotated_{task_id[:8]}.zip",
    )


@router.get("/{task_id}/original")
def download_original(task_id: str, db: Session = Depends(get_db)):
    """下载原始文档。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task or not task.file_path:
        raise HTTPException(status_code=404, detail="文件不存在")
    if not os.path.exists(task.file_path):
        raise HTTPException(status_code=404, detail="文件已丢失")
    return FileResponse(
        task.file_path,
        media_type="application/octet-stream",
        filename=task.filename,
    )


@router.delete("/{task_id}")
def delete_task(task_id: str, db: Session = Depends(get_db)):
    """删除任务及其相关文件。"""
    import shutil
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    if task.celery_task_id and task.status in ("pending", "running"):
        try:
            from server.services.celery_tasks import celery_app
            celery_app.control.revoke(task.celery_task_id, terminate=True)
        except Exception:
            pass

    output_dir = os.path.join(
        os.path.dirname(__file__), "..", "..", "output", task_id
    )
    if os.path.isdir(output_dir):
        shutil.rmtree(output_dir, ignore_errors=True)

    db.query(RiskPoint).filter(RiskPoint.task_id == task_id).delete()
    db.query(ReviewPage).filter(ReviewPage.task_id == task_id).delete()
    db.delete(task)
    db.commit()
    return {"detail": "已删除", "task_id": task_id}


@router.post("/{task_id}/cancel")
def cancel_task(task_id: str, db: Session = Depends(get_db)):
    """取消正在进行的审查任务。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task.status not in ("pending", "running"):
        raise HTTPException(status_code=400, detail="只能取消等待中或审查中的任务")

    if task.celery_task_id:
        try:
            from server.services.celery_tasks import celery_app
            celery_app.control.revoke(task.celery_task_id, terminate=True)
        except Exception:
            pass

    task.status = "cancelled"
    task.progress_message = "用户已取消"
    db.commit()
    return {"task_id": task_id, "status": "cancelled"}


# ── 辅助函数 ────────────────────────────────────────────────

def _task_to_response(task: ReviewTask) -> ReviewTaskResponse:
    pages = []
    for p in task.pages:
        img_url = None
        if p.page_image_path and os.path.exists(p.page_image_path):
            img_url = f"/api/tasks/{task.id}/pages/{p.page_index}/image"
        annotated_url = None
        if p.annotated_image_path and os.path.exists(p.annotated_image_path):
            annotated_url = f"/api/tasks/{task.id}/pages/{p.page_index}/annotated"
        pages.append(ReviewPageResponse(
            page_index=p.page_index,
            page_score=p.page_score,
            image_url=img_url,
            annotated_url=annotated_url,
        ))

    risk_summary = None
    if task.risks:
        summary = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        for r in task.risks:
            cat = r.category or "low"
            if cat in summary:
                summary[cat] += 1
        risk_summary = summary

    return ReviewTaskResponse(
        task_id=task.id,
        filename=task.filename,
        review_mode=task.review_mode,
        status=task.status,
        created_at=task.created_at,
        updated_at=task.updated_at,
        error=task.error,
        progress=task.progress or 0,
        progress_message=task.progress_message,
        review_time=task.review_time,
        overall_score=task.overall_score,
        overall_risk_level=task.overall_risk_level,
        pages=pages,
        risk_summary=risk_summary,
    )
