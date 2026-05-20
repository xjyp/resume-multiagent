"""简历筛选评估智能体：根据条件评估简历是否通过筛选。"""
from __future__ import annotations

import json
import logging

from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

SCREENING_EVAL_PROMPT = """你是一位专业的HR筛选专家。请根据以下筛选标准对候选人简历进行评估。

## 候选人信息:
{extracted_data_json}

## 筛选标准:
{criteria_json}

{position_section}
## 输出格式（纯JSON）
{{
  "pass": true或false,
  "score": 0到100的整数,
  "match_details": {{
    "internship_requirement": "met 或 not_met 或 not_required",
    "work_experience_requirement": "met 或 not_met 或 not_required",
    "min_work_years": "met 或 not_met 或 not_required",
    "university_tier": "met 或 not_met 或 not_required",
    "first_degree_tier": "met 或 not_met 或 not_required",
    "highest_degree_tier": "met 或 not_met 或 not_required",
    "min_education": "met 或 not_met 或 not_required",
    "keyword_match": ["匹配到的关键词列表"]
  }},
  "fail_reasons": ["不满足的原因1", "不满足的原因2"],
  "strengths": ["优势1", "优势2"],
  "summary": "一句话评价"
}}

重要：
- score 反映候选人与岗位的匹配度，60分以上表示基本合格
- pass 应根据筛选标准严格判断
- 如果筛选标准中某项为 optional 或未设置，对应 match_details 填 not_required
- 只输出 JSON"""

POSITION_SECTION_TEMPLATE = """## 目标岗位: {position_name}
岗位描述: {position_description}
必备技能: {required_skills}
加分技能: {preferred_skills}

请额外评估候选人对该岗位的技能匹配程度。在 match_details 中增加以下字段：
- "skill_match": "strong"（必备技能大部分匹配）/ "partial"（部分匹配）/ "weak"（几乎不匹配）
- "position_fit": "一句话描述候选人与岗位的整体匹配度"

"""


class ScreeningAgent:
    def __init__(self, client: QwenClient, model: str = "qwen-plus"):
        self.client = client
        self.model = model

    def evaluate_resume(self, extracted_data: dict, criteria: dict) -> dict:
        """评估简历是否通过筛选条件。"""
        # 确定性预检查：快速过滤明显不符合的简历
        precheck_fail = self._precheck(extracted_data, criteria)
        # 技能软检查（不强制 fail，仅记录）
        skill_warning = self._skill_precheck(extracted_data, criteria)

        if precheck_fail:
            logger.info(f"[筛选评估] 预检查未通过: {precheck_fail}")
            return {
                "pass": False,
                "score": 0,
                "match_details": self._build_match_details(extracted_data, criteria, all_fail=True),
                "fail_reasons": precheck_fail,
                "strengths": [],
                "summary": "未通过基本条件筛选",
            }

        # LLM 评估
        position_section = ""
        if criteria.get("position_name"):
            position_section = POSITION_SECTION_TEMPLATE.format(
                position_name=criteria.get("position_name", ""),
                position_description=criteria.get("position_description", ""),
                required_skills=json.dumps(criteria.get("required_skills", []), ensure_ascii=False),
                preferred_skills=json.dumps(criteria.get("preferred_skills", []), ensure_ascii=False),
            )

        prompt = SCREENING_EVAL_PROMPT.format(
            extracted_data_json=json.dumps(extracted_data, ensure_ascii=False, indent=2),
            criteria_json=json.dumps(criteria, ensure_ascii=False, indent=2),
            position_section=position_section,
        )

        try:
            response = self.client.call_text_model(
                system_prompt="你是HR筛选专家，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.model,
                temperature=0.1,
                max_tokens=2048,
                response_format={"type": "json_object"},
            )
            result = parse_json_response(response)
            result = self._normalize(result)

            logger.info(
                f"[筛选评估] 完成: pass={result.get('pass')}, "
                f"score={result.get('score')}, "
                f"fail_reasons={result.get('fail_reasons', [])}"
            )
            return result

        except Exception as e:
            logger.error(f"[筛选评估] 失败: {e}")
            return {
                "pass": False,
                "score": 0,
                "match_details": {},
                "fail_reasons": [f"评估失败: {e}"],
                "strengths": [],
                "summary": "评估异常",
            }

    def _precheck(self, data: dict, criteria: dict) -> list[str]:
        """确定性预检查，返回失败原因列表（空列表表示通过）。"""
        reasons = []
        tier_order = {"985": 3, "211": 2, "普通": 1, "海外": 2}

        # 第一学历院校层级硬检查
        first_tier = criteria.get("first_degree_tier", "any")
        if first_tier != "any":
            candidate_tier = data.get("first_degree_tier", "普通")
            if tier_order.get(candidate_tier, 0) < tier_order.get(first_tier, 0):
                reasons.append(f"第一学历院校层级不满足: 要求{first_tier}，实际{candidate_tier}")

        # 最高学历院校层级硬检查
        highest_tier = criteria.get("highest_degree_tier", "any")
        if highest_tier != "any":
            candidate_tier = data.get("highest_degree_tier", "普通")
            if tier_order.get(candidate_tier, 0) < tier_order.get(highest_tier, 0):
                reasons.append(f"最高学历院校层级不满足: 要求{highest_tier}，实际{candidate_tier}")

        # 最低学历硬检查
        min_edu = criteria.get("min_education", "")
        if min_edu:
            edu_order = {"大专": 1, "本科": 2, "硕士": 3, "博士": 4}
            candidate_edu = data.get("highest_education", "")
            if edu_order.get(candidate_edu, 0) < edu_order.get(min_edu, 0):
                reasons.append(f"学历不满足: 要求{min_edu}及以上，实际{candidate_edu or '未知'}")

        # 工作年限硬检查
        min_years = criteria.get("min_work_years", 0)
        if min_years and min_years > 0:
            candidate_years = data.get("work_years", 0)
            if candidate_years < min_years:
                reasons.append(f"工作年限不满足: 要求{min_years}年，实际{candidate_years}年")

        # 实习经历硬检查
        if criteria.get("internship_required") == "required":
            if data.get("has_internship") != "yes":
                reasons.append("要求有实习经历，但简历中未发现")

        # 工作经历硬检查
        if criteria.get("work_experience_required") == "required":
            if data.get("has_work_experience") != "yes":
                reasons.append("要求有工作经历，但简历中未发现")

        return reasons

    def _skill_precheck(self, data: dict, criteria: dict) -> list[str]:
        """技能软检查：必备技能无匹配时记录警告（不强制 fail）。"""
        warnings = []
        required_skills = criteria.get("required_skills", [])
        if not required_skills:
            return warnings
        candidate_skills = [s.lower() for s in data.get("skills", [])]
        matched = False
        for req in required_skills:
            if any(req.lower() in cs for cs in candidate_skills):
                matched = True
                break
        if not matched:
            warnings.append(f"候选人技能与岗位必备技能匹配度低（需要: {', '.join(required_skills)}）")
        return warnings

    def _build_match_details(self, data: dict, criteria: dict, all_fail: bool = False) -> dict:
        if all_fail:
            return {
                "internship_requirement": "not_met" if criteria.get("internship_required") == "required" else "not_required",
                "work_experience_requirement": "not_met" if criteria.get("work_experience_required") == "required" else "not_required",
                "min_work_years": "not_met" if criteria.get("min_work_years", 0) > 0 else "not_required",
                "first_degree_tier": "not_met" if criteria.get("first_degree_tier", "any") != "any" else "not_required",
                "highest_degree_tier": "not_met" if criteria.get("highest_degree_tier", "any") != "any" else "not_required",
                "min_education": "not_met" if criteria.get("min_education", "") else "not_required",
                "keyword_match": [],
            }
        return {}

    def _normalize(self, data: dict) -> dict:
        data.setdefault("pass", False)
        data.setdefault("score", 0)
        data.setdefault("match_details", {})
        data.setdefault("fail_reasons", [])
        data.setdefault("strengths", [])
        data.setdefault("summary", "")
        return data
