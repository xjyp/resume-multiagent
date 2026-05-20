"""报告生成智能体：汇总审查结果 + 风险点，生成结构化审查报告。"""
from __future__ import annotations

import json
import logging
from datetime import datetime

from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

REPORT_PROMPT = """你是一位专业文档审查报告撰写专家。请根据以下审查结果和风险点，生成一份结构化的审查报告。

## 审查模式: {mode_label}
## 文件名: {filename}
## 审查时间: {review_time}

## 维度评分:
{dimension_scores}

## 风险点列表:
{risk_points_json}

## 风险汇总:
{risk_summary}

## 各页面审查发现:
{page_findings}

{deep_analysis_section}

## 输出格式（纯JSON）
```json
{{
  "title": "文档审查报告",
  "summary": "100字以内的审查总结",
  "overall_score": 0-100,
  "overall_risk_level": "critical|high|medium|low",
  "score_breakdown": [
    {{"dimension": "维度名", "score": 0-100, "weight": "权重", "comment": "简评"}}
  ],
  "key_findings": [
    {{"severity": "critical|high|medium|low", "title": "发现标题", "detail": "详细描述", "suggestion": "建议"}}
  ],
  "recommendations": ["改进建议1", "改进建议2"],
  "conclusion": "总结评价"
}}
```

只输出 JSON，不要输出其他内容。"""


class ReportGeneratorAgent:
    def __init__(self, client: QwenClient, model: str = "qwen-plus"):
        self.client = client
        self.model = model

    def generate_report(
        self,
        filename: str,
        review_mode: str,
        dimension_scores: dict,
        overall_score: int,
        risk_points: list[dict],
        risk_summary: dict,
        overall_risk_level: str,
        review_results: list[dict] | None = None,
        deep_analysis: dict | None = None,
    ) -> dict:
        """生成结构化审查报告。"""
        from agents.risk_marker_agent import MODE_LABELS

        mode_label = MODE_LABELS.get(review_mode, "文档审查")
        review_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 构建页面发现摘要
        page_findings = "无页面级审查数据"
        if review_results:
            findings = []
            for r in review_results:
                page_idx = r.get("page_index", r.get("slide_number", 0))
                score = r.get("overall_score", 0)
                issues = r.get("issues", [])
                findings.append(
                    f"第{page_idx}页: 评分 {score}, 发现 {len(issues)} 个问题"
                )
            page_findings = "\n".join(findings)

        # 构建深度分析段落（仅简历模式）
        deep_analysis_section = ""
        if deep_analysis and review_mode == "resume":
            ta = deep_analysis.get("timeline_analysis", {})
            ca = deep_analysis.get("contradiction_analysis", {})
            aa = deep_analysis.get("ai_trace_analysis", {})
            deep_analysis_section = f"""## 简历深度分析结果

### 时间线分析
- 时间段提取: {json.dumps(ta.get('periods', []), ensure_ascii=False)}
- 发现问题: {json.dumps(ta.get('issues', []), ensure_ascii=False)}
- 总结: {ta.get('summary', '无')}

### 前后逻辑矛盾
- 矛盾点: {json.dumps(ca.get('claims', []), ensure_ascii=False)}
- 悬空技能: {json.dumps(ca.get('orphan_skills', []), ensure_ascii=False)}
- 总结: {ca.get('summary', '无')}

### AI生成痕迹检测
- 水分指数: {aa.get('ai_score', 0)}/100
- 空洞词汇数: {aa.get('buzzword_count', 0)}
- 检测到词汇: {json.dumps(aa.get('buzzwords_found', []), ensure_ascii=False)}
- 证据: {json.dumps(aa.get('evidence', []), ensure_ascii=False)}
- 总结: {aa.get('summary', '无')}"""

        prompt = REPORT_PROMPT.format(
            mode_label=mode_label,
            filename=filename,
            review_time=review_time,
            dimension_scores=json.dumps(dimension_scores, ensure_ascii=False, indent=2),
            risk_points_json=json.dumps(risk_points[:30], ensure_ascii=False, indent=2),
            risk_summary=json.dumps(risk_summary, ensure_ascii=False),
            page_findings=page_findings,
            deep_analysis_section=deep_analysis_section,
        )

        try:
            response = self.client.call_text_model(
                system_prompt="你是文档审查报告撰写专家，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.model,
                temperature=0.3,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
            report = parse_json_response(response)

            # 标准化
            report.setdefault("title", "文档审查报告")
            report.setdefault("summary", "")
            report.setdefault("overall_score", overall_score)
            report.setdefault("overall_risk_level", overall_risk_level)
            report.setdefault("score_breakdown", [])
            report.setdefault("key_findings", [])
            report.setdefault("recommendations", [])
            report.setdefault("conclusion", "")

            # 附加元数据
            report["metadata"] = {
                "filename": filename,
                "review_mode": review_mode,
                "review_time": review_time,
                "total_risk_points": len(risk_points),
                "risk_summary": risk_summary,
            }

            # 简历模式附加深度分析
            if deep_analysis and review_mode == "resume":
                report["deep_analysis"] = deep_analysis

            logger.info(
                f"[报告生成] 完成: 总分 {report['overall_score']}, "
                f"风险等级 {report['overall_risk_level']}, "
                f"关键发现 {len(report.get('key_findings', []))} 条"
            )
            return report

        except Exception as e:
            logger.error(f"[报告生成] 失败: {e}")
            return {
                "title": "文档审查报告",
                "summary": f"报告生成失败: {e}",
                "overall_score": overall_score,
                "overall_risk_level": overall_risk_level,
                "score_breakdown": [],
                "key_findings": [],
                "recommendations": [],
                "conclusion": "",
                "error": str(e),
            }
