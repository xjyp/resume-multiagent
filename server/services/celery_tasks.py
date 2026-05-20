"""Celery 异步任务：文档审查流水线。"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

from celery import Celery

# 确保项目根目录在 sys.path 中
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery(
    "review_agent",
    broker=REDIS_URL,
    backend=REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    task_track_started=True,
)


def review_document_task(task_id: str, file_path: str, review_mode: str):
    """执行文档审查流水线：解析 → 渲染 → 审查 → 风险识别 → 报告。"""
    if _PROJECT_ROOT not in sys.path:
        sys.path.insert(0, _PROJECT_ROOT)

    from server.models.database import SessionLocal
    from server.models.task import ReviewTask, ReviewPage, RiskPoint

    db = SessionLocal()
    try:
        task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
        if not task:
            return {"error": "task not found"}

        task.status = "running"
        task.progress = 0
        task.progress_message = "正在初始化审查..."
        db.commit()

        start_time = time.time()
        config = json.loads(task.config_json) if task.config_json else {}
        output_dir = os.path.join(_PROJECT_ROOT, "output", task_id)
        os.makedirs(output_dir, exist_ok=True)

        def _update_progress(pct: int, msg: str):
            t = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
            if t:
                t.progress = pct
                t.progress_message = msg
                db.commit()

        def _check_cancelled():
            t = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
            if t and t.status == "cancelled":
                raise RuntimeError("任务已被用户取消")

        def _progress_cb(stage: str, pct: int, detail: str = ""):
            _update_progress(pct, f"{stage} — {detail}" if detail else stage)

        _check_cancelled()

        # 运行审查工作流
        from workflow.review_graph import run_review_workflow
        final_state = run_review_workflow(
            file_path=file_path,
            review_mode=review_mode,
            config=config,
            output_dir=output_dir,
            progress_callback=_progress_cb,
        )
        _check_cancelled()

        if final_state.get("status") == "failed":
            raise RuntimeError(final_state.get("error", "审查工作流失败"))

        # 更新任务数据
        task.document_data_json = json.dumps(
            final_state.get("document_data", {}), ensure_ascii=False
        )
        task.overall_score = final_state.get("overall_score", 0)
        task.overall_risk_level = final_state.get("overall_risk_level", "low")
        task.report_json = json.dumps(
            final_state.get("report", {}), ensure_ascii=False
        )
        db.commit()
        _check_cancelled()

        # 创建页面记录
        old_pages = db.query(ReviewPage).filter(ReviewPage.task_id == task_id).all()
        for p in old_pages:
            db.delete(p)
        db.flush()

        page_images = final_state.get("page_images", [])
        annotated_images = final_state.get("annotated_images", [])
        review_results = final_state.get("review_results", [])

        for i in range(max(len(page_images), len(annotated_images), len(review_results))):
            page_score = None
            if i < len(review_results):
                page_score = review_results[i].get("overall_score")

            review_data = None
            if i < len(review_results):
                review_data = json.dumps(review_results[i], ensure_ascii=False)

            page_record = ReviewPage(
                task_id=task_id,
                page_index=i,
                page_image_path=page_images[i] if i < len(page_images) else None,
                annotated_image_path=annotated_images[i] if i < len(annotated_images) else None,
                page_score=page_score,
                review_data_json=review_data,
            )
            db.add(page_record)
        db.commit()
        _check_cancelled()

        # 创建风险点记录
        old_risks = db.query(RiskPoint).filter(RiskPoint.task_id == task_id).all()
        for r in old_risks:
            db.delete(r)
        db.flush()

        risk_points = final_state.get("risk_points", [])
        for rp in risk_points:
            loc = rp.get("location", {})
            risk_record = RiskPoint(
                task_id=task_id,
                risk_id=rp.get("id", ""),
                category=rp.get("category", "low"),
                risk_type=rp.get("type", ""),
                location_text=loc.get("text_snippet", ""),
                page_index=loc.get("page"),
                description=rp.get("description", ""),
                suggestion=rp.get("suggestion", ""),
                text_snippet=loc.get("text_snippet", ""),
            )
            db.add(risk_record)
        db.commit()

        # 完成
        elapsed = round(time.time() - start_time)
        _update_progress(100, "审查完成")
        task.review_time = elapsed
        task.status = "completed"
        task.progress_message = "审查完成"
        db.commit()

        logger.info(f"[审查完成] task={task_id}, 耗时={elapsed}s, 分数={task.overall_score}")
        return {"task_id": task_id, "status": "completed"}

    except RuntimeError as e:
        if "取消" in str(e):
            logger.info(f"审查任务 {task_id} 已被用户取消")
            task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
            if task:
                task.status = "cancelled"
                task.progress_message = "用户已取消"
                db.commit()
            return {"task_id": task_id, "status": "cancelled"}
        raise
    except Exception as e:
        logger.error(f"审查任务 {task_id} 失败: {e}", exc_info=True)
        task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
        if task:
            task.status = "failed"
            task.error = str(e)
            db.commit()
        return {"error": str(e)}
    finally:
        db.close()
