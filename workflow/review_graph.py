"""文档审查 LangGraph 工作流：解析 → 渲染 → 审查 → 风险 → 报告。"""
from __future__ import annotations

import json
import logging
import os

from langgraph.graph import StateGraph, START, END

from workflow.review_state import ReviewState, create_initial_review_state
from agents.document_parser_agent import DocumentParserAgent
from agents.reviewer_agent import ReviewerAgent
from agents.risk_marker_agent import RiskMarkerAgent, ResumeDeepAnalyzer
from agents.report_generator_agent import ReportGeneratorAgent
from agents.interview_guide_agent import InterviewGuideAgent
from utils.qwen_client import QwenClient
from utils.risk_markers import annotate_all_pages

logger = logging.getLogger(__name__)


def build_review_graph(config: dict, progress_callback=None) -> StateGraph:
    """构建文档审查工作流。"""

    def _progress(stage: str, pct: int, detail: str = ""):
        if progress_callback:
            progress_callback(stage, pct, detail)

    # ── 节点 1: 解析文档 ──
    def parse_document_node(state: ReviewState) -> dict:
        _progress("解析文档", 10, "正在提取文档结构和文本...")
        file_path = state["file_path"]
        output_dir = state.get("output_dir", "./output")

        parser = DocumentParserAgent(output_dir=output_dir)
        result = parser.run(file_path)

        _progress("解析文档", 20, f"解析完成: {result['total_pages']} 页")
        return {
            "document_data": result["document_data"],
            "full_text": result["full_text"],
            "file_type": result["file_type"],
            "total_pages": result["total_pages"],
            "page_images": result["page_images"],
        }

    # ── 节点 2: 审查文档 ──
    def review_document_node(state: ReviewState) -> dict:
        _progress("审查文档", 30, "正在进行 VL 视觉扫描和文本深度分析...")

        client = QwenClient()
        review_mode = state.get("review_mode", "resume")
        page_images = state.get("page_images", [])
        full_text = state.get("full_text", "")

        reviewer = ReviewerAgent(client)
        results = reviewer.review_all_pages(page_images, full_text, review_mode)

        # 聚合评分
        dimensions = config.get("review", {}).get("dimensions", [])
        aggregated = reviewer.aggregate_scores(results, dimensions)

        _progress("审查文档", 60, f"审查完成: 总分 {aggregated['overall_score']}")
        return {
            "review_results": results,
            "dimension_scores": aggregated["dimension_scores"],
            "overall_score": aggregated["overall_score"],
        }

    # ── 节点 3: 识别风险 ──
    def identify_risks_node(state: ReviewState) -> dict:
        _progress("识别风险", 70, "正在识别文档风险点...")

        client = QwenClient()
        review_mode = state.get("review_mode", "resume")
        full_text = state.get("full_text", "")

        risk_agent = RiskMarkerAgent(client)
        risk_result = risk_agent.identify_risks(full_text, review_mode)

        _progress("识别风险", 80,
                   f"发现 {len(risk_result['risk_points'])} 个风险点, "
                   f"等级: {risk_result['overall_risk_level']}")
        return {
            "risk_points": risk_result["risk_points"],
            "risk_summary": risk_result["risk_summary"],
            "overall_risk_level": risk_result["overall_risk_level"],
        }

    # ── 节点 4: 简历深度分析 ──
    def deep_analysis_node(state: ReviewState) -> dict:
        review_mode = state.get("review_mode", "resume")
        if review_mode != "resume":
            _progress("深度分析", 82, "非简历模式，跳过深度分析")
            return {}
        _progress("深度分析", 72, "正在进行时间线断层、逻辑矛盾、AI痕迹检测...")
        client = QwenClient()
        full_text = state.get("full_text", "")
        analyzer = ResumeDeepAnalyzer(client)
        deep_result = analyzer.analyze(full_text)
        _progress("深度分析", 82, "深度分析完成")
        return {"deep_analysis": deep_result}

    # ── 节点 5: 面试指南生成（已移至按需 API，此处跳过） ──
    def interview_guide_node(state: ReviewState) -> dict:
        return {}

    # ── 节点 6: 生成报告 + 风险标注 ──
    def generate_report_node(state: ReviewState) -> dict:
        _progress("生成报告", 90, "正在生成审查报告和风险标注...")

        client = QwenClient()
        output_dir = state.get("output_dir", "./output")

        report_agent = ReportGeneratorAgent(client)
        report = report_agent.generate_report(
            filename=state.get("filename", ""),
            review_mode=state.get("review_mode", "resume"),
            dimension_scores=state.get("dimension_scores", {}),
            overall_score=state.get("overall_score", 0),
            risk_points=state.get("risk_points", []),
            risk_summary=state.get("risk_summary", {}),
            overall_risk_level=state.get("overall_risk_level", "low"),
            review_results=state.get("review_results"),
            deep_analysis=state.get("deep_analysis"),
        )

        # 风险标注图片
        page_images = state.get("page_images", [])
        risk_points = state.get("risk_points", [])
        risk_by_page = _group_risks_by_page(risk_points)
        annotated_dir = os.path.join(output_dir, "annotated")
        annotated = annotate_all_pages(page_images, risk_by_page, annotated_dir)

        _progress("生成报告", 95, "报告和标注生成完成")

        return {
            "report": report,
            "annotated_images": annotated,
        }

    # ── 节点 5: 完成 ──
    def finalize_node(state: ReviewState) -> dict:
        score = state.get("overall_score", 0)
        risk = state.get("overall_risk_level", "low")
        _progress("审查完成", 100, f"总分: {score}, 风险等级: {risk}")
        logger.info(f"[审查完成] 总分={score}, 风险={risk}")
        return {"status": "completed"}

    # 构建图
    graph = StateGraph(ReviewState)

    graph.add_node("parse_document", parse_document_node)
    graph.add_node("review_document", review_document_node)
    graph.add_node("identify_risks", identify_risks_node)
    graph.add_node("deep_analysis", deep_analysis_node)
    graph.add_node("interview_guide", interview_guide_node)
    graph.add_node("generate_report", generate_report_node)
    graph.add_node("finalize", finalize_node)

    graph.add_edge(START, "parse_document")
    graph.add_edge("parse_document", "review_document")
    graph.add_edge("review_document", "identify_risks")
    graph.add_edge("identify_risks", "deep_analysis")
    graph.add_edge("deep_analysis", "interview_guide")
    graph.add_edge("interview_guide", "generate_report")
    graph.add_edge("generate_report", "finalize")
    graph.add_edge("finalize", END)

    return graph


def run_review_workflow(
    file_path: str,
    review_mode: str,
    config: dict,
    output_dir: str,
    progress_callback=None,
) -> ReviewState:
    """运行文档审查工作流。"""
    graph = build_review_graph(config, progress_callback=progress_callback)
    compiled = graph.compile()

    initial_state = create_initial_review_state(
        file_path, review_mode, config, output_dir
    )
    final_state = compiled.invoke(initial_state)
    return final_state


def _group_risks_by_page(risk_points: list[dict]) -> dict[int, list[dict]]:
    """将风险点按页码分组。"""
    by_page: dict[int, list[dict]] = {}
    for rp in risk_points:
        loc = rp.get("location", {})
        page = loc.get("page", 1) - 1  # 转为 0-indexed
        by_page.setdefault(page, []).append(rp)
    return by_page
