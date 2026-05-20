"""批量简历筛选异步任务。"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)


def screening_batch_task(batch_id: str):
    """执行批量简历筛选流水线。"""
    from server.models.database import SessionLocal
    from server.models.screening import ScreeningBatch, ScreeningResult

    db = SessionLocal()
    cancel_event = threading.Event()

    try:
        batch = db.query(ScreeningBatch).filter(ScreeningBatch.id == batch_id).first()
        if not batch:
            return {"error": "batch not found"}

        batch.status = "running"
        batch.progress = 0
        batch.progress_message = "正在初始化筛选..."
        db.commit()

        start_time = time.time()
        criteria = json.loads(batch.criteria_json) if batch.criteria_json else {}

        # 查找该批次的所有结果记录（已在上传时创建）
        results_records = (
            db.query(ScreeningResult)
            .filter(ScreeningResult.batch_id == batch_id)
            .order_by(ScreeningResult.created_at)
            .all()
        )
        file_paths = [r.file_path for r in results_records if r.file_path]
        filenames = [r.filename for r in results_records]

        config = {}
        config_path = os.path.join(_PROJECT_ROOT, "config.yaml")
        if os.path.exists(config_path):
            import yaml
            with open(config_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f)

        # 用户设置的并发数优先于 config.yaml 默认值
        if "max_workers" in criteria:
            user_workers = int(criteria.pop("max_workers"))
            if "screening" not in config:
                config["screening"] = {}
            config["screening"]["max_workers"] = max(1, min(user_workers, 50))

        output_dir = os.path.join(_PROJECT_ROOT, "output", "screening", batch_id)
        os.makedirs(output_dir, exist_ok=True)

        _db_lock = threading.Lock()

        def _update_progress(pct: int, msg: str):
            with _db_lock:
                b = db.query(ScreeningBatch).filter(ScreeningBatch.id == batch_id).first()
                if b:
                    # 检测用户是否在 UI 上取消了任务
                    if b.status == "cancelled":
                        cancel_event.set()
                        return
                    b.progress = pct
                    b.progress_message = msg
                    db.commit()

        def _progress_cb(stage: str, pct: int, detail: str = ""):
            _update_progress(pct, f"{stage} — {detail}" if detail else stage)

        # 运行筛选工作流（传入取消信号）
        from workflow.screening_graph import run_screening_workflow
        final_state = run_screening_workflow(
            batch_id=batch_id,
            criteria=criteria,
            file_paths=file_paths,
            filenames=filenames,
            config=config,
            output_dir=output_dir,
            progress_callback=_progress_cb,
            cancel_event=cancel_event,
        )

        # 如果被取消，写回已完成的部分结果
        cancelled = cancel_event.is_set()

        wf_results = final_state.get("results", [])
        for wf_result in wf_results:
            idx = wf_result.get("index", 0)
            if idx < len(results_records):
                rec = results_records[idx]
                rec.extracted_data_json = json.dumps(
                    wf_result.get("extracted_data", {}), ensure_ascii=False
                )
                rec.screening_score = wf_result.get("score", 0)
                rec.pass_fail = wf_result.get("pass_fail", "fail")
                rec.fail_reasons_json = json.dumps(
                    wf_result.get("fail_reasons", []), ensure_ascii=False
                )
                rec.screening_result_json = json.dumps(
                    wf_result.get("screening_result", {}), ensure_ascii=False
                )
                rec.screening_time = wf_result.get("screening_time")
                rec.status = rec.pass_fail

        elapsed = round(time.time() - start_time)
        batch.passed_count = final_state.get("passed_count", 0)
        batch.failed_count = final_state.get("failed_count", 0)
        batch.screening_time = elapsed

        if cancelled:
            batch.progress = batch.progress or 0
            batch.progress_message = f"已取消（已完成 {len(wf_results)} 份）"
            batch.status = "cancelled"
            logger.info(
                f"[筛选取消] batch={batch_id}, 已处理={len(wf_results)}, "
                f"通过={batch.passed_count}, 未通过={batch.failed_count}"
            )
        else:
            batch.progress = 100
            batch.progress_message = "筛选完成"
            batch.status = "completed"
            logger.info(
                f"[筛选完成] batch={batch_id}, 耗时={elapsed}s, "
                f"通过={batch.passed_count}, 未通过={batch.failed_count}"
            )

        db.commit()
        return {"batch_id": batch_id, "status": batch.status}

    except Exception as e:
        logger.error(f"筛选任务 {batch_id} 失败: {e}", exc_info=True)
        batch = db.query(ScreeningBatch).filter(ScreeningBatch.id == batch_id).first()
        if batch:
            batch.status = "failed"
            batch.error = str(e)
            db.commit()
        return {"error": str(e)}
    finally:
        db.close()
