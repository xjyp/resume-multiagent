"""文档审查智能体：VL 视觉扫描 + 文本深度分析，按 10 个维度评分。"""
from __future__ import annotations

import json
import logging

from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

# ── 第一步：VL 模型视觉描述 ──

VL_DOC_REVIEW_PROMPT = """你是一位专业的文档排版审核专家。请仔细查看这份文档的页面图片，从以下角度描述你观察到的内容：

1. **排版格式**: 字体、字号是否统一，标题层级是否清晰，段落间距是否合理
2. **视觉层次**: 标题与正文是否有明显的视觉区分，重要信息是否突出
3. **对齐与间距**: 各元素是否对齐，边距是否均匀，行距是否合理
4. **信息密度**: 页面内容是否过于拥挤或过于稀疏
5. **整体观感**: 文档是否专业整洁，是否存在明显的格式问题

请按以下 JSON 格式输出：
```json
{{
  "visual_description": "200字以内的整体视觉描述",
  "format_issues": ["格式问题1", "格式问题2"],
  "positive_aspects": ["好的方面1", "好的方面2"],
  "overall_impression": "一句话总结"
}}
```

只输出 JSON。"""


# ── 第二步：文本模型结构化评分 ──

TEXT_REVIEW_PROMPT = """你是一位专业文档审查专家。请根据以下 VL 模型的视觉描述和文档文本，按 10 个维度进行评分。

## 审查模式: {mode_label}
{mode_rules}

## VL 模型视觉描述:
{vl_description}

## 文档文本:
{full_text}

## 评分维度与权重

| 维度 | 权重 | 评分要点 |
|------|------|---------|
| spelling_grammar | 20% | 错别字、语法错误、标点符号使用 |
| format_consistency | 15% | 字体/标题/列表/编号格式是否统一 |
| completeness | 15% | 是否缺少必要章节或信息 |
| logical_flow | 10% | 章节顺序、逻辑是否连贯 |
| factual_accuracy | 10% | 日期/数据是否矛盾，信息是否一致 |
| risk_compliance | 10% | 敏感信息、合规性问题 |
| readability | 5% | 长句、生僻术语、可读性 |
| data_accuracy | 5% | 数字格式、百分比、单位 |
| terminology | 5% | 术语使用是否前后一致 |
| professional_tone | 5% | 措辞是否专业得体 |

## 输出格式（纯JSON）
```json
{{
  "overall_score": 0-100,
  "dimension_scores": {{
    "spelling_grammar": 0-100,
    "format_consistency": 0-100,
    "completeness": 0-100,
    "logical_flow": 0-100,
    "factual_accuracy": 0-100,
    "risk_compliance": 0-100,
    "readability": 0-100,
    "data_accuracy": 0-100,
    "terminology": 0-100,
    "professional_tone": 0-100
  }},
  "issues": [
    {{
      "dimension": "维度名",
      "severity": "high|medium|low",
      "location": "问题位置（章节/段落）",
      "description": "具体问题描述",
      "original_text": "原文片段",
      "suggestion": "修改建议"
    }}
  ],
  "general_feedback": "总体评价和最重要的3条改进建议"
}}
```

重要：
- overall_score 必须是各维度按权重加权的结果
- issues 中每个问题都要有具体的原文片段和修改建议
- 只输出 JSON。"""


# 模式特定规则
MODE_RULES_MAP = {
    "resume": """### 简历审查
重点检查：个人信息完整性、时间线连贯性、技能与经历匹配度、敏感信息泄露。""",
}

MODE_LABELS_MAP = {
    "resume": "HR提效·简历审查",
}


class ReviewerAgent:
    """文档审查智能体：VL 视觉扫描 → 文本模型 10 维度评分。"""

    def __init__(self, client: QwenClient, vision_model: str = "qwen-vl-plus",
                 text_model: str = "qwen-plus"):
        self.client = client
        self.vision_model = vision_model
        self.text_model = text_model

    def review_page(
        self,
        page_image_path: str,
        full_text: str,
        page_index: int,
        review_mode: str = "resume",
    ) -> dict:
        """审查单页：VL 视觉扫描 + 文本模型评分。"""
        try:
            # 第一步：VL 视觉扫描
            vl_response = self.client.call_vision_model(
                image_path=page_image_path,
                text_prompt=VL_DOC_REVIEW_PROMPT,
                model=self.vision_model,
                temperature=0.3,
                max_tokens=2048,
            )
            logger.info(f"[VL审查] 第{page_index + 1}页视觉扫描完成")

            # 第二步：文本模型评分
            mode_label = MODE_LABELS_MAP.get(review_mode, "文档审查")
            mode_rules = MODE_RULES_MAP.get(review_mode, "")

            review_prompt = TEXT_REVIEW_PROMPT.format(
                mode_label=mode_label,
                mode_rules=mode_rules,
                vl_description=vl_response[:3000],
                full_text=full_text[:8000],
            )

            text_response = self.client.call_text_model(
                system_prompt="你是文档审查专家，只输出纯 JSON 格式。",
                user_prompt=review_prompt,
                model=self.text_model,
                temperature=0.1,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
            review = parse_json_response(text_response)

            # 标准化
            review["page_index"] = page_index
            review.setdefault("overall_score", 0)
            review.setdefault("dimension_scores", {})
            review.setdefault("issues", [])
            review.setdefault("general_feedback", "")

            for issue in review.get("issues", []):
                issue["page_index"] = page_index

            score = review["overall_score"]
            logger.info(
                f"[文本审查] 第{page_index + 1}页完成, "
                f"分数: {score}, 问题数: {len(review['issues'])}"
            )
            return review

        except Exception as e:
            logger.error(f"[审查] 第{page_index + 1}页失败: {e}")
            return {
                "page_index": page_index,
                "overall_score": 0,
                "dimension_scores": {},
                "issues": [],
                "general_feedback": f"审查失败: {e}",
            }

    def review_all_pages(
        self,
        page_images: list[str],
        full_text: str,
        review_mode: str = "resume",
    ) -> list[dict]:
        """审查所有页面。"""
        results = []
        for i, img_path in enumerate(page_images):
            review = self.review_page(img_path, full_text, i, review_mode)
            results.append(review)
        return results

    def aggregate_scores(
        self,
        review_results: list[dict],
        weights: list[dict] | None = None,
    ) -> dict:
        """聚合所有页面的评分，计算总维度分数和综合分。"""
        if not review_results:
            return {
                "dimension_scores": {},
                "overall_score": 0,
            }

        # 维度权重
        weight_map = {}
        if weights:
            for w in weights:
                weight_map[w["name"]] = w["weight"]
        else:
            weight_map = {
                "spelling_grammar": 0.20,
                "format_consistency": 0.15,
                "completeness": 0.15,
                "logical_flow": 0.10,
                "factual_accuracy": 0.10,
                "risk_compliance": 0.10,
                "readability": 0.05,
                "data_accuracy": 0.05,
                "terminology": 0.05,
                "professional_tone": 0.05,
            }

        # 收集所有页面的维度分数
        dim_scores: dict[str, list[int]] = {}
        for r in review_results:
            for dim, score in r.get("dimension_scores", {}).items():
                dim_scores.setdefault(dim, []).append(score)

        # 计算平均维度分
        avg_dim_scores = {}
        for dim, scores in dim_scores.items():
            avg_dim_scores[dim] = round(sum(scores) / len(scores))

        # 加权总分
        overall = 0
        total_weight = 0
        for dim, score in avg_dim_scores.items():
            w = weight_map.get(dim, 0)
            overall += score * w
            total_weight += w
        if total_weight > 0:
            overall = round(overall / total_weight)
        else:
            overall = round(sum(avg_dim_scores.values()) / max(len(avg_dim_scores), 1))

        # 收集所有问题
        all_issues = []
        for r in review_results:
            all_issues.extend(r.get("issues", []))

        return {
            "dimension_scores": avg_dim_scores,
            "overall_score": overall,
            "total_issues": len(all_issues),
            "issues": all_issues,
        }
