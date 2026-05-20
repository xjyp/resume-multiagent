"""审查详情 API：页面图片、风险点、审查报告。"""
from __future__ import annotations

import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from server.models.database import get_db
from server.models.task import ReviewTask, ReviewPage, RiskPoint
from server.models.schemas import (
    RiskPointResponse, RiskListResponse,
    ReviewReportResponse, DimensionScore,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tasks", tags=["reviews"])


@router.get("/{task_id}/pages/{page_index}/image")
def get_page_image(task_id: str, page_index: int, db: Session = Depends(get_db)):
    """获取页面原始图片。"""
    page = db.query(ReviewPage).filter(
        ReviewPage.task_id == task_id,
        ReviewPage.page_index == page_index,
    ).first()
    if not page or not page.page_image_path:
        raise HTTPException(status_code=404, detail="页面图片不存在")
    if not os.path.exists(page.page_image_path):
        raise HTTPException(status_code=404, detail="图片文件已丢失")
    return FileResponse(page.page_image_path, media_type="image/png")


@router.get("/{task_id}/pages/{page_index}/annotated")
def get_annotated_image(task_id: str, page_index: int, db: Session = Depends(get_db)):
    """获取带风险标注的页面图片。"""
    page = db.query(ReviewPage).filter(
        ReviewPage.task_id == task_id,
        ReviewPage.page_index == page_index,
    ).first()
    if not page or not page.annotated_image_path:
        raise HTTPException(status_code=404, detail="标注图片不存在")
    if not os.path.exists(page.annotated_image_path):
        raise HTTPException(status_code=404, detail="标注图片文件已丢失")
    return FileResponse(page.annotated_image_path, media_type="image/png")


@router.get("/{task_id}/risks", response_model=RiskListResponse)
def get_risks(task_id: str, db: Session = Depends(get_db)):
    """获取任务的所有风险点。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    risks = db.query(RiskPoint).filter(RiskPoint.task_id == task_id).all()
    risk_responses = []
    for r in risks:
        risk_responses.append(RiskPointResponse(
            risk_id=r.risk_id,
            category=r.category,
            risk_type=r.risk_type,
            location_text=r.location_text,
            page_index=r.page_index,
            description=r.description,
            suggestion=r.suggestion,
            text_snippet=r.text_snippet,
        ))

    risk_summary = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for r in risks:
        cat = r.category or "low"
        if cat in risk_summary:
            risk_summary[cat] += 1

    return RiskListResponse(
        risks=risk_responses,
        risk_summary=risk_summary,
        overall_risk_level=task.overall_risk_level,
    )


@router.get("/{task_id}/report", response_model=ReviewReportResponse)
def get_report(task_id: str, db: Session = Depends(get_db)):
    """获取审查报告。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not task.report_json:
        raise HTTPException(status_code=404, detail="报告尚未生成")

    try:
        report = json.loads(task.report_json)
    except Exception:
        raise HTTPException(status_code=500, detail="报告数据解析失败")

    score_breakdown = []
    for item in report.get("score_breakdown", []):
        score_breakdown.append(DimensionScore(
            dimension=item.get("dimension", ""),
            score=item.get("score", 0),
            weight=item.get("weight", ""),
            comment=item.get("comment", ""),
        ))

    return ReviewReportResponse(
        title=report.get("title", ""),
        summary=report.get("summary", ""),
        overall_score=report.get("overall_score", task.overall_score or 0),
        overall_risk_level=report.get("overall_risk_level", task.overall_risk_level or "low"),
        score_breakdown=score_breakdown,
        key_findings=report.get("key_findings", []),
        recommendations=report.get("recommendations", []),
        conclusion=report.get("conclusion", ""),
        metadata=report.get("metadata"),
        deep_analysis=report.get("deep_analysis"),
        interview_guide=report.get("interview_guide"),
    )


@router.post("/{task_id}/generate-letter")
def generate_letter(task_id: str, letter_type: str = "rejection", db: Session = Depends(get_db)):
    """生成拒信或邀约信。letter_type: rejection | invitation"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not task.report_json:
        raise HTTPException(status_code=400, detail="报告尚未生成")

    try:
        report = json.loads(task.report_json)
    except Exception:
        raise HTTPException(status_code=500, detail="报告数据解析失败")

    from agents.interview_guide_agent import InterviewGuideAgent
    from utils.qwen_client import QwenClient

    agent = InterviewGuideAgent(QwenClient())
    candidate_name = os.path.splitext(task.filename)[0]
    key_findings = [f.get("title", "") for f in report.get("key_findings", [])]

    letter = agent.generate_letter(
        letter_type=letter_type,
        candidate_name=candidate_name,
        overall_score=task.overall_score or 0,
        risk_level=task.overall_risk_level or "low",
        review_summary=report.get("summary", ""),
        key_findings=key_findings,
    )
    return letter


@router.post("/{task_id}/interview-guide")
def generate_interview_guide(task_id: str, db: Session = Depends(get_db)):
    """按需生成面试追问指南。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not task.report_json:
        raise HTTPException(status_code=400, detail="报告尚未生成，无法生成追问指南")

    report = json.loads(task.report_json)
    deep_analysis = report.get("deep_analysis", {})

    # 获取简历原文
    full_text = ""
    if task.document_data_json:
        try:
            doc_data = json.loads(task.document_data_json)
            full_text = doc_data.get("full_text", "")
        except Exception:
            pass
    if not full_text:
        full_text = report.get("metadata", {}).get("full_text", "")
    if not full_text:
        raise HTTPException(status_code=400, detail="无法获取简历原文")

    from agents.interview_guide_agent import InterviewGuideAgent
    from utils.qwen_client import QwenClient

    agent = InterviewGuideAgent(QwenClient())
    guide = agent.generate_interview_guide(full_text, deep_analysis)

    # 将追问指南写回报告
    report["interview_guide"] = guide
    task.report_json = json.dumps(report, ensure_ascii=False)
    db.commit()

    return guide


@router.post("/{task_id}/layout-analysis")
def run_layout_analysis(task_id: str, db: Session = Depends(get_db)):
    """按需执行视觉版面分析。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    from agents.layout_analyzer_agent import LayoutAnalyzerAgent
    from utils.qwen_client import QwenClient

    # 获取页面图片路径
    pages = db.query(ReviewPage).filter(ReviewPage.task_id == task_id).all()
    page_images = [p.page_image_path for p in pages if p.page_image_path and os.path.exists(p.page_image_path)]

    if not page_images:
        raise HTTPException(status_code=400, detail="无页面图片可供分析")

    agent = LayoutAnalyzerAgent(QwenClient())
    layout_result = agent.analyze_all_pages_layout(page_images)
    return layout_result


@router.post("/{task_id}/density-analysis")
def run_density_analysis(task_id: str, db: Session = Depends(get_db)):
    """按需执行信息密度分析。"""
    task = db.query(ReviewTask).filter(ReviewTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    # 从 document_data_json 或 page review 中提取文本
    full_text = ""
    if task.document_data_json:
        try:
            doc_data = json.loads(task.document_data_json)
            full_text = doc_data.get("full_text", "")
        except Exception:
            pass
    if not full_text and task.report_json:
        # fallback: 从 report metadata 获取
        try:
            report = json.loads(task.report_json)
            full_text = report.get("metadata", {}).get("full_text", "")
        except Exception:
            pass

    if not full_text:
        # 从页面 review_data 中拼接
        pages = db.query(ReviewPage).filter(ReviewPage.task_id == task_id).all()
        for p in pages:
            if p.review_data_json:
                try:
                    rd = json.loads(p.review_data_json)
                    # original text may be in review data
                except Exception:
                    pass
        raise HTTPException(status_code=400, detail="无文本数据可供分析")

    from agents.layout_analyzer_agent import LayoutAnalyzerAgent
    from utils.qwen_client import QwenClient

    agent = LayoutAnalyzerAgent(QwenClient())
    density_result = agent.analyze_density(full_text)
    return density_result
