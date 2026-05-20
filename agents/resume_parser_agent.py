"""简历信息提取智能体：用 LLM 从简历文本中提取结构化信息。"""
from __future__ import annotations

import json
import logging

from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

RESUME_EXTRACTION_PROMPT = """你是一位专业的HR简历信息提取专家。请从以下简历文本中提取结构化信息。

## 简历文本:
{full_text}

## 输出格式（纯JSON）
{{
  "name": "姓名",
  "contact": {{
    "email": "邮箱，没有则为空字符串",
    "phone": "电话，没有则为空字符串",
    "other": "其他联系方式"
  }},
  "education": [
    {{
      "university": "学校名称",
      "tier": "985/211/普通/海外",
      "degree": "学历(大专/本科/硕士/博士)",
      "major": "专业",
      "start_date": "起始时间",
      "end_date": "结束时间"
    }}
  ],
  "first_degree": {{
    "university": "第一学历（最早的全日制学历）学校名称",
    "tier": "第一学历学校层次: 985/211/普通/海外",
    "degree": "第一学历(大专/本科)",
    "major": "专业"
  }},
  "highest_education": "最高学历(如博士/硕士/本科/大专)",
  "highest_degree": {{
    "university": "最高学历学校名称",
    "tier": "最高学历学校层次: 985/211/普通/海外",
    "degree": "最高学历(大专/本科/硕士/博士)",
    "major": "专业"
  }},
  "first_degree_tier": "第一学历学校层次: 985/211/普通/海外",
  "highest_degree_tier": "最高学历学校层次: 985/211/普通/海外",
  "internship_experience": [
    {{
      "company": "公司名",
      "position": "职位",
      "duration": "时长",
      "description": "工作内容简述"
    }}
  ],
  "has_internship": "yes 或 no",
  "work_experience": [
    {{
      "company": "公司名",
      "position": "职位",
      "start_date": "起始时间",
      "end_date": "结束时间",
      "description": "工作内容简述"
    }}
  ],
  "has_work_experience": "yes 或 no",
  "work_years": 0.0,
  "company_names": ["公司1", "公司2"],
  "skills": ["技能1", "技能2"],
  "summary": "50字以内简历摘要"
}}

重要：
- work_years 请根据工作经历计算总年数，没有工作经历则为 0
- first_degree 是指最早获得的全日制学历（通常是本科或大专），highest_degree 是指最高学历
- tier 请根据国内985/211高校名单判断，不在名单内的填"普通"，海外高校填"海外"
- 如果简历只有一段教育经历，则 first_degree 和 highest_degree 可能是同一个
- 如果某项信息在简历中找不到，填空字符串或空数组
- 只输出 JSON"""


class ResumeParserAgent:
    def __init__(self, client: QwenClient, model: str = "qwen-plus"):
        self.client = client
        self.model = model

    def extract_resume_info(self, full_text: str) -> dict:
        """从简历文本中提取结构化信息。"""
        prompt = RESUME_EXTRACTION_PROMPT.format(full_text=full_text[:10000])

        try:
            response = self.client.call_text_model(
                system_prompt="你是简历信息提取专家，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.model,
                temperature=0.1,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
            result = parse_json_response(response)
            result = self._normalize(result)

            logger.info(
                f"[简历提取] 完成: 姓名={result.get('name', '未知')}, "
                f"第一学历层次={result.get('first_degree_tier', '未知')}, "
                f"最高学历层次={result.get('highest_degree_tier', '未知')}, "
                f"工作年限={result.get('work_years', 0)}"
            )
            return result

        except Exception as e:
            logger.error(f"[简历提取] 失败: {e}")
            return self._empty_result(str(e))

    def _normalize(self, data: dict) -> dict:
        """标准化提取结果，确保字段完整。"""
        defaults = {
            "name": "",
            "contact": {"email": "", "phone": "", "other": ""},
            "education": [],
            "first_degree": {"university": "", "tier": "普通", "degree": "", "major": ""},
            "highest_education": "",
            "highest_degree": {"university": "", "tier": "普通", "degree": "", "major": ""},
            "first_degree_tier": "普通",
            "highest_degree_tier": "普通",
            "internship_experience": [],
            "has_internship": "no",
            "work_experience": [],
            "has_work_experience": "no",
            "work_years": 0.0,
            "company_names": [],
            "skills": [],
            "summary": "",
        }
        for key, default in defaults.items():
            if key not in data:
                data[key] = default

        data["has_internship"] = "yes" if data["has_internship"] in ("yes", "Yes", True) else "no"
        data["has_work_experience"] = "yes" if data["has_work_experience"] in ("yes", "Yes", True) else "no"

        # 从 education 列表推导 first_degree / highest_degree（兜底）
        edu_list = data.get("education", [])
        if edu_list and not data.get("first_degree", {}).get("university"):
            data["first_degree"] = {
                "university": edu_list[-1].get("university", ""),
                "tier": edu_list[-1].get("tier", "普通"),
                "degree": edu_list[-1].get("degree", ""),
                "major": edu_list[-1].get("major", ""),
            }
            data["first_degree_tier"] = data["first_degree"]["tier"]
        if edu_list and not data.get("highest_degree", {}).get("university"):
            data["highest_degree"] = {
                "university": edu_list[0].get("university", ""),
                "tier": edu_list[0].get("tier", "普通"),
                "degree": edu_list[0].get("degree", ""),
                "major": edu_list[0].get("major", ""),
            }
            data["highest_degree_tier"] = data["highest_degree"]["tier"]
        try:
            data["work_years"] = float(data["work_years"])
        except (ValueError, TypeError):
            data["work_years"] = 0.0

        return data

    def _empty_result(self, error: str = "") -> dict:
        return {
            "name": "",
            "contact": {"email": "", "phone": "", "other": ""},
            "education": [],
            "first_degree": {"university": "", "tier": "普通", "degree": "", "major": ""},
            "highest_education": "",
            "highest_degree": {"university": "", "tier": "普通", "degree": "", "major": ""},
            "first_degree_tier": "普通",
            "highest_degree_tier": "普通",
            "internship_experience": [],
            "has_internship": "no",
            "work_experience": [],
            "has_work_experience": "no",
            "work_years": 0.0,
            "company_names": [],
            "skills": [],
            "summary": "",
            "error": error,
        }
