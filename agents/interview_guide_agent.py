"""面试指南智能体：基于审查深度分析生成针对性面试追问，以及自动生成邀约/拒信。"""
from __future__ import annotations

import json
import logging

from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

INTERVIEW_GUIDE_PROMPT = """你是一位资深HR面试顾问。根据以下简历审查深度分析结果，为面试官生成"防作弊"面试追问指南。

## 候选人简历全文（摘要）:
{resume_summary}

## 深度分析结果:

### 时间线分析:
{timeline_issues}

### 逻辑矛盾:
{contradictions}

### AI生成痕迹:
{ai_trace}

## 任务
请针对每个可疑点，生成面试时可以连环追问的问题。问题应该：
1. 具体且有深度，让真正做过的人能答上来，但编造的人会露馅
2. 从浅到深递进，形成"追问链"
3. 包含期望的正确回答方向，帮助面试官判断

## 输出格式（纯JSON）
```json
{{
  "interview_questions": [
    {{
      "target": "针对的问题点（如：某段项目经历的真实性）",
      "severity": "high|medium|low",
      "questions": [
        "第1个追问（切入点）",
        "第2个追问（深入）",
        "第3个追问（核心验证）"
      ],
      "expected_answer_hint": "正确回答应包含的关键点",
      "red_flags": ["如果候选人这样回答，说明可能在编造"]
    }}
  ],
  "overall_assessment": "一句话面试建议"
}}
```

只输出 JSON。"""


LETTER_GENERATION_PROMPT = """你是一位专业的HR文案专家。请根据简历审查结果，生成一封{letter_type}。

## 候选人姓名: {candidate_name}
## 岗位: {position}
## 审查评分: {overall_score}/100
## 风险等级: {risk_level}

## 审查摘要:
{review_summary}

## 关键发现:
{key_findings}

## 任务
请生成一封专业的{letter_type}。要求：
- 语气得体、专业、温暖
- 如果是拒信，需要委婉但明确，可以针对简历中的亮点给予肯定，让候选人感到被尊重
- 如果是邀约信，要体现对候选人能力的认可，表达期待面试的诚意
- 控制在200字以内
- 不要暴露AI审查的具体细节，只用自然的方式提及

## 输出格式（纯JSON）
```json
{{
  "subject": "邮件主题",
  "body": "邮件正文",
  "tone": "专业且温暖"
}}
```

只输出 JSON。"""


class InterviewGuideAgent:
    """面试指南生成器。"""

    def __init__(self, client: QwenClient, model: str = "qwen-plus"):
        self.client = client
        self.model = model

    def generate_interview_guide(self, full_text: str, deep_analysis: dict) -> dict:
        """基于深度分析结果生成面试追问指南。"""
        timeline_issues = "无异常"
        ta = deep_analysis.get("timeline_analysis", {})
        if ta.get("issues"):
            timeline_issues = json.dumps(ta["issues"], ensure_ascii=False, indent=2)

        contradictions = "未发现矛盾"
        ca = deep_analysis.get("contradiction_analysis", {})
        if ca.get("claims"):
            contradictions = json.dumps(ca["claims"], ensure_ascii=False, indent=2)

        ai_trace = "未检测到明显AI痕迹"
        aa = deep_analysis.get("ai_trace_analysis", {})
        if aa.get("ai_score", 0) > 30:
            ai_trace = f"水分指数: {aa.get('ai_score', 0)}/100\n检测词汇: {json.dumps(aa.get('buzzwords_found', []), ensure_ascii=False)}\n证据: {json.dumps(aa.get('evidence', []), ensure_ascii=False)}"

        prompt = INTERVIEW_GUIDE_PROMPT.format(
            resume_summary=full_text[:4000],
            timeline_issues=timeline_issues,
            contradictions=contradictions,
            ai_trace=ai_trace,
        )

        try:
            response = self.client.call_text_model(
                system_prompt="你是资深HR面试顾问，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.model,
                temperature=0.3,
                max_tokens=3000,
                response_format={"type": "json_object"},
            )
            result = parse_json_response(response)
            result.setdefault("interview_questions", [])
            result.setdefault("overall_assessment", "")
            logger.info(f"[面试指南] 生成完成: {len(result['interview_questions'])} 个追问组")
            return result
        except Exception as e:
            logger.error(f"[面试指南] 生成失败: {e}")
            return {"interview_questions": [], "overall_assessment": f"生成失败: {e}"}

    def generate_letter(
        self,
        letter_type: str,
        candidate_name: str,
        overall_score: int,
        risk_level: str,
        review_summary: str,
        key_findings: list[str],
        position: str = "应聘岗位",
    ) -> dict:
        """生成邀约信或拒信。"""
        letter_label = "拒信（感谢信）" if letter_type == "rejection" else "面试邀约信"
        prompt = LETTER_GENERATION_PROMPT.format(
            letter_type=letter_label,
            candidate_name=candidate_name,
            position=position,
            overall_score=overall_score,
            risk_level=risk_level,
            review_summary=review_summary[:500],
            key_findings=json.dumps(key_findings[:5], ensure_ascii=False),
        )

        try:
            response = self.client.call_text_model(
                system_prompt="你是专业HR文案专家，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.model,
                temperature=0.5,
                max_tokens=1500,
                response_format={"type": "json_object"},
            )
            result = parse_json_response(response)
            result.setdefault("subject", "")
            result.setdefault("body", "")
            result.setdefault("tone", "")
            logger.info(f"[{letter_type}] 信件生成完成")
            return result
        except Exception as e:
            logger.error(f"[{letter_type}] 信件生成失败: {e}")
            return {"subject": "", "body": f"生成失败: {e}", "tone": ""}
