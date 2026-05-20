"""多模态版面分析智能体：视觉心理学评分 + 信息密度热力图。"""
from __future__ import annotations

import json
import logging
import re

from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

# ── 视觉版面分析 prompt ──

LAYOUT_ANALYSIS_PROMPT = """你是一位专业的视觉心理学和排版设计专家，正在审查一份简历的视觉呈现。请仔细观察简历的页面图片，从视觉心理学角度进行专业分析。

## 分析维度

### 1. 排版一致性（Typography Consistency）
- 使用的字体种类是否超过3种？（超过3种扣分）
- 字号层级是否清晰？（标题 > 小标题 > 正文 > 辅助信息）
- 加粗/斜体的使用是否合理统一？

### 2. 视觉层次与主次分明度（Visual Hierarchy）
- 关键信息（姓名、核心技能、重要项目）是否视觉突出？
- HR 5秒快速浏览时，最重要的信息是否会被第一眼看到？
- 留白是否合理？信息是否过度拥挤或过于稀疏？

### 3. 专业度与美感（Professional Aesthetics）
- 整体配色是否专业？（过于花哨扣分）
- 排版是否整洁有序？
- 是否有明显的对齐问题？
- 是否有设计感但不浮夸？

### 4. 阅读体验（Reading Experience）
- 信息分区是否清晰？（教育、工作经历、技能等板块是否易区分）
- 列表/要点使用是否恰当？
- 整体是否便于快速扫描提取关键信息？

## 输出格式（纯JSON）
```json
{{
  "visual_professionalism_score": 0到100,
  "dimension_scores": {{
    "typography_consistency": 0到100,
    "visual_hierarchy": 0到100,
    "professional_aesthetics": 0到100,
    "reading_experience": 0到100
  }},
  "font_types_estimated": 估计使用的字体种类数,
  "issues": [
    {{
      "dimension": "维度名",
      "severity": "high|medium|low",
      "description": "具体问题描述",
      "suggestion": "改进建议"
    }}
  ],
  "highlights": ["排版亮点1", "排版亮点2"],
  "summary": "一句话视觉评价"
}}
```

重要：
- 评分标准：90+=专业设计师水准，70-89=良好，50-69=一般，<50=需要重做
- 只输出 JSON。"""


# ── 信息密度分析 prompt ──

DENSITY_ANALYSIS_PROMPT = """你是一位简历信息密度分析专家。请分析以下简历文本的每个段落/条目，评估其"信息密度"——即干货含量。

## 简历文本:
{full_text}

## 分析规则
每个文本段落的密度评分（0-100）：
- **高密度（70-100）**：包含具体数据（百分比、金额、人数、时间）、明确技术栈、可量化的成果、具体项目细节
- **中密度（40-69）**：有实质内容但缺乏具体数据支撑，描述较为笼统但有方向性
- **低密度（0-39）**：空洞的套话（"深刻理解"、"积极推动"、"全面负责"）、无法验证的泛泛之谈、纯粹占篇幅的废话

## 输出格式（纯JSON）
```json
{{
  "segments": [
    {{
      "text": "原文片段（前50字）",
      "density_score": 0到100,
      "category": "data_rich|substantive|generic|filler",
      "highlight": "如果高密度，标注关键词（数据/技术/成果）",
      "fluff_words": ["如果是低密度，标注空洞词汇"]
    }}
  ],
  "overall_density_score": 0到100,
  "density_distribution": {{
    "data_rich": 高密度段落数,
    "substantive": 中密度段落数,
    "generic": 一般段落数,
    "filler": 废话段落数
  }},
  "summary": "一句话密度评价"
}}
```

只输出 JSON。"""


# 密度颜色映射
DENSITY_COLORS = {
    "data_rich": "#22c55e",     # green
    "substantive": "#3b82f6",   # blue
    "generic": "#f59e0b",       # amber
    "filler": "#ef4444",        # red
}

DENSITY_LABELS = {
    "data_rich": "高密度·干货",
    "substantive": "中等·有实质",
    "generic": "一般·偏笼统",
    "filler": "低密度·套话",
}


class LayoutAnalyzerAgent:
    """多模态版面分析：视觉心理学评分 + 信息密度热力图。"""

    def __init__(self, client: QwenClient, vision_model: str = "qwen-vl-plus",
                 text_model: str = "qwen-plus"):
        self.client = client
        self.vision_model = vision_model
        self.text_model = text_model

    def analyze_layout(self, page_image_path: str) -> dict:
        """用 VL 模型分析简历页面的视觉排版质量。"""
        try:
            response = self.client.call_vision_model(
                image_path=page_image_path,
                text_prompt=LAYOUT_ANALYSIS_PROMPT,
                model=self.vision_model,
                temperature=0.3,
                max_tokens=3000,
            )
            result = parse_json_response(response)
            result.setdefault("visual_professionalism_score", 50)
            result.setdefault("dimension_scores", {})
            result.setdefault("issues", [])
            result.setdefault("highlights", [])
            result.setdefault("summary", "")
            logger.info(
                f"[版面分析] 视觉专业度: {result['visual_professionalism_score']}, "
                f"问题数: {len(result['issues'])}"
            )
            return result
        except Exception as e:
            logger.error(f"[版面分析] 失败: {e}")
            return {
                "visual_professionalism_score": 0,
                "dimension_scores": {},
                "issues": [],
                "highlights": [],
                "summary": f"分析失败: {e}",
            }

    def analyze_density(self, full_text: str) -> dict:
        """分析简历文本的信息密度，生成热力图数据。"""
        prompt = DENSITY_ANALYSIS_PROMPT.format(full_text=full_text[:8000])
        try:
            response = self.client.call_text_model(
                system_prompt="你是简历信息密度分析专家，只输出纯 JSON 格式。",
                user_prompt=prompt,
                model=self.text_model,
                temperature=0.1,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
            result = parse_json_response(response)
            result.setdefault("segments", [])
            result.setdefault("overall_density_score", 50)
            result.setdefault("density_distribution", {})
            result.setdefault("summary", "")

            # 为每个段落实化颜色和标签
            for seg in result["segments"]:
                cat = seg.get("category", "generic")
                seg["color"] = DENSITY_COLORS.get(cat, "#9ca3af")
                seg["label"] = DENSITY_LABELS.get(cat, "未知")

            logger.info(
                f"[密度分析] 总分: {result['overall_density_score']}, "
                f"段落: {len(result['segments'])}, "
                f"分布: {json.dumps(result['density_distribution'], ensure_ascii=False)}"
            )
            return result
        except Exception as e:
            logger.error(f"[密度分析] 失败: {e}")
            return {
                "segments": [],
                "overall_density_score": 0,
                "density_distribution": {},
                "summary": f"分析失败: {e}",
            }

    def analyze_all_pages_layout(self, page_images: list[str]) -> dict:
        """分析所有页面的版面（取第一页为主，聚合评分）。"""
        if not page_images:
            return {
                "visual_professionalism_score": 0,
                "dimension_scores": {},
                "issues": [],
                "highlights": [],
                "summary": "无页面图片",
            }

        # 分析第一页（最重要）
        primary = self.analyze_layout(page_images[0])

        # 如果有多页，取平均（简化处理）
        if len(page_images) > 1:
            scores = [primary["visual_professionalism_score"]]
            for img in page_images[1:3]:  # 最多分析前3页
                page_result = self.analyze_layout(img)
                scores.append(page_result["visual_professionalism_score"])
                primary["issues"].extend(page_result.get("issues", []))
                primary["highlights"].extend(page_result.get("highlights", []))
            primary["visual_professionalism_score"] = round(sum(scores) / len(scores))

        return primary
