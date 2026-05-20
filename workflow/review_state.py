"""文档审查工作流状态定义。"""
from __future__ import annotations

from typing import TypedDict


class ReviewState(TypedDict, total=False):
    """文档审查工作流状态。"""

    # 输入
    file_path: str
    file_type: str           # docx | pdf
    review_mode: str         # resume | expense | document
    filename: str

    # 文档解析
    document_data: dict
    full_text: str
    total_pages: int

    # 页面渲染
    page_images: list[str]

    # 审查结果
    review_results: list[dict]
    dimension_scores: dict
    overall_score: int

    # 风险识别
    risk_points: list[dict]
    risk_summary: dict
    overall_risk_level: str

    # 深度分析（简历模式）
    deep_analysis: dict

    # 面试指南（简历模式）
    interview_guide: dict

    # 报告
    report: dict

    # 风险标注图片
    annotated_images: list[str]

    # 状态
    status: str              # running | completed | failed
    error: str

    # 配置
    config: dict
    output_dir: str


def create_initial_review_state(
    file_path: str,
    review_mode: str,
    config: dict,
    output_dir: str,
) -> ReviewState:
    """创建初始审查状态。"""
    import os
    from pathlib import Path

    ext = Path(file_path).suffix.lower().lstrip(".")
    filename = os.path.basename(file_path)

    return ReviewState(
        file_path=file_path,
        file_type=ext,
        review_mode=review_mode,
        filename=filename,
        document_data={},
        full_text="",
        total_pages=0,
        page_images=[],
        review_results=[],
        dimension_scores={},
        overall_score=0,
        risk_points=[],
        risk_summary={},
        overall_risk_level="low",
        deep_analysis={},
        interview_guide={},
        report={},
        annotated_images=[],
        status="running",
        error="",
        config=config,
        output_dir=output_dir,
    )
