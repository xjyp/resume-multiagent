"""风险识别智能体：用 LLM 识别文档中的风险点。"""
from __future__ import annotations

import json
import logging
import time

from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

RISK_IDENTIFY_PROMPT = """你是一位专业的文档风险审查专家。请根据以下文档内容，识别所有潜在风险点。

当前日期: {current_date}

## 审查模式: {mode_label}
{mode_specific_rules}

## 文档内容:
{full_text}

## 风险等级定义
- critical: 法律/合规风险，如身份证号、银行卡号等敏感信息泄露；严重虚假信息
- high: 事实矛盾，如时间线冲突、数据前后不一致；严重遗漏
- medium: 格式问题，如排版混乱、字体不一致、缺失必要章节；中度逻辑问题
- low: 小错误，如错别字、标点错误、轻微措辞不当

## 风险类型 (type) 分类
- data_leak: 敏感信息泄露
- factual_error: 事实错误或矛盾
- format_issue: 格式问题
- missing_section: 缺少必要章节
- logical_gap: 逻辑漏洞
- spelling_error: 错别字/语法错误
- inconsistency: 数据/术语不一致
- compliance: 合规问题
- unclear: 表述不清

## 输出格式（纯JSON）
```json
{{
  "risk_points": [
    {{
      "id": "risk_001",
      "location": {{
        "section_index": 0,
        "paragraph_index": 0,
        "page": 1,
        "text_snippet": "相关原文片段"
      }},
      "category": "critical|high|medium|low",
      "type": "风险类型",
      "description": "具体风险描述",
      "suggestion": "修改建议"
    }}
  ],
  "risk_summary": {{
    "critical": 0,
    "high": 0,
    "medium": 0,
    "low": 0
  }},
  "overall_risk_level": "critical|high|medium|low"
}}
```

只输出 JSON，不要输出其他内容。"""

RESUME_RULES = """
### 简历审查重点
1. 敏感信息：身份证号、银行卡号、密码等是否暴露
2. 时间线：教育和工作经历的日期是否连贯、有无重叠或空窗期
3. 完整性：是否包含个人信息、教育背景、工作经历、技能等必要板块
4. 一致性：同一信息在不同位置是否一致（如学历、工作时间）
5. 真实性：是否有明显夸大或矛盾（如技能与经验不匹配）
6. 格式：字体、标点、排版是否统一
7. 错别字：是否有拼写或语法错误"""

# ── 简历深度分析专用 prompt ──

RESUME_DEEP_ANALYSIS_PROMPT = """你是一位资深 HR 简历分析师，需要对简历进行三项深度分析。请严格按要求输出 JSON。

当前日期: {current_date}

## 简历全文:
{full_text}

## 分析任务

### 任务一：时间线重叠与断层深度分析
请从简历中提取所有教育经历和工作经历的时间段（起止年月），按时间轴排列，检查：
- 是否存在**时间重叠**（两段经历在时间上有交叉）
- 是否存在**超过3个月的空白期**（两段经历之间无任何说明的空窗）
对每个发现的重叠或空白，结合行业背景猜测可能原因（如：考研、考公、自由职业、隐瞒经历、gap year 等）。

### 任务二：前后逻辑矛盾审判
仔细对比候选人的"自我评价/技能声明"与"实际项目/工作描述"：
- 自我评价中声称的能力（如"精通0到1架构设计"、"主导大型项目"）
- 实际项目描述中的真实角色（如"负责日常维护和Bug修复"、"参与协助"）
- 检测"含金量错配"：声明的高级别能力与实际执行的底层工作之间的差距
- 检测技能列表中列出的技能是否在项目经历中有实际使用的证据

### 任务三：AI 生成简历痕迹检测
分析简历是否存在 AI 大模型生成的典型痕迹：
- 高频空洞词汇：如"深刻理解"、"积极推动"、"全面负责"、"深入参与"、"有效提升"、"显著改善"、"致力于"等泛化表述
- 排版过于工整完美，每段经历描述结构高度雷同（如同一个模板生成）
- 缺乏具体数据支撑，全是定性描述（"显著提升"但无具体百分比或数字）
- 项目成果描述过于宏大但缺乏细节（"推动公司数字化转型"但无具体系统/模块）
给出一个"水分指数"(0-100)，0=完全真实质朴，100=高度疑似AI生成。

## 输出格式（纯JSON）
```json
{{
  "timeline_analysis": {{
    "periods": [
      {{"type": "education|work", "description": "经历描述", "start": "YYYY-MM", "end": "YYYY-MM"}}
    ],
    "issues": [
      {{
        "type": "overlap|gap",
        "period_a": "时间段A描述",
        "period_b": "时间段B描述",
        "duration_months": 0,
        "possible_reason": "可能原因分析",
        "severity": "high|medium|low"
      }}
    ],
    "summary": "一句话总结时间线状况"
  }},
  "contradiction_analysis": {{
    "claims": [
      {{"claim": "候选人声称的能力", "evidence": "实际项目中的反证", "severity": "high|medium|low"}}
    ],
    "orphan_skills": ["列在技能中但项目经历中未体现的技能"],
    "summary": "一句话总结矛盾状况"
  }},
  "ai_trace_analysis": {{
    "ai_score": 0,
    "buzzword_count": 0,
    "buzzwords_found": ["检测到的空洞词汇"],
    "template_pattern_score": 0,
    "lack_of_data_score": 0,
    "evidence": ["具体证据1", "具体证据2"],
    "summary": "一句话总结AI痕迹"
  }}
}}
```

只输出 JSON，不要输出其他内容。"""


class ResumeDeepAnalyzer:
    """简历深度分析：时间线断层、逻辑矛盾、AI痕迹检测。"""

    def __init__(self, client: QwenClient, model: str = "qwen-plus"):
        self.client = client
        self.model = model

    def analyze(self, full_text: str) -> dict:
        prompt = RESUME_DEEP_ANALYSIS_PROMPT.format(
            current_date=time.strftime("%Y年%m月%d日"),
            full_text=full_text[:12000],
        )
        try:
            response = self.client.call_text_model(
                system_prompt="你是资深HR简历分析师，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.model,
                temperature=0.1,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
            result = parse_json_response(response)
            result.setdefault("timeline_analysis", {"periods": [], "issues": [], "summary": ""})
            result.setdefault("contradiction_analysis", {"claims": [], "orphan_skills": [], "summary": ""})
            result.setdefault("ai_trace_analysis", {"ai_score": 0, "buzzword_count": 0, "buzzwords_found": [], "template_pattern_score": 0, "lack_of_data_score": 0, "evidence": [], "summary": ""})
            logger.info(
                f"[深度分析] 完成: 时间线问题 {len(result['timeline_analysis'].get('issues', []))} 个, "
                f"矛盾 {len(result['contradiction_analysis'].get('claims', []))} 个, "
                f"AI水分指数 {result['ai_trace_analysis'].get('ai_score', 0)}"
            )
            return result
        except Exception as e:
            logger.error(f"[深度分析] 失败: {e}")
            return {
                "timeline_analysis": {"periods": [], "issues": [], "summary": f"分析失败: {e}"},
                "contradiction_analysis": {"claims": [], "orphan_skills": [], "summary": ""},
                "ai_trace_analysis": {"ai_score": 0, "buzzword_count": 0, "buzzwords_found": [], "template_pattern_score": 0, "lack_of_data_score": 0, "evidence": [], "summary": ""},
            }



MODE_RULES = {
    "resume": RESUME_RULES,
}

MODE_LABELS = {
    "resume": "HR提效·简历审查",
}


class RiskMarkerAgent:
    def __init__(self, client: QwenClient, model: str = "qwen-plus"):
        self.client = client
        self.model = model

    def identify_risks(
        self,
        full_text: str,
        review_mode: str = "resume",
    ) -> dict:
        """识别文档中的风险点。"""
        mode_label = MODE_LABELS.get(review_mode, "文档审查")
        mode_rules = MODE_RULES.get(review_mode, RESUME_RULES)

        prompt = RISK_IDENTIFY_PROMPT.format(
            current_date=time.strftime("%Y年%m月%d日"),
            mode_label=mode_label,
            mode_specific_rules=mode_rules,
            full_text=full_text[:12000],
        )

        try:
            response = self.client.call_text_model(
                system_prompt="你是文档风险审查专家，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.model,
                temperature=0.1,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
            result = parse_json_response(response)

            # 标准化输出
            result.setdefault("risk_points", [])
            result.setdefault("risk_summary", {"critical": 0, "high": 0, "medium": 0, "low": 0})
            result.setdefault("overall_risk_level", "low")

            # 确保 risk_summary 与实际一致
            summary = {"critical": 0, "high": 0, "medium": 0, "low": 0}
            for rp in result["risk_points"]:
                cat = rp.get("category", "low")
                if cat in summary:
                    summary[cat] += 1
            result["risk_summary"] = summary

            # 根据 summary 确定 overall_risk_level
            if summary["critical"] > 0:
                result["overall_risk_level"] = "critical"
            elif summary["high"] > 0:
                result["overall_risk_level"] = "high"
            elif summary["medium"] > 0:
                result["overall_risk_level"] = "medium"
            else:
                result["overall_risk_level"] = "low"

            logger.info(
                f"[风险识别] 完成: {len(result['risk_points'])} 个风险点, "
                f"等级: {result['overall_risk_level']}, "
                f"分布: {json.dumps(summary, ensure_ascii=False)}"
            )
            return result

        except Exception as e:
            logger.error(f"[风险识别] 失败: {e}")
            return {
                "risk_points": [],
                "risk_summary": {"critical": 0, "high": 0, "medium": 0, "low": 0},
                "overall_risk_level": "low",
                "error": str(e),
            }
