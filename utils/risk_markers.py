"""风险标注：在文档页面图片上叠加风险点标记。"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

# 风险等级 → 颜色映射
RISK_COLORS = {
    "critical": (220, 38, 38),   # 红色
    "high": (234, 88, 12),       # 橙色
    "medium": (202, 138, 4),     # 黄色
    "low": (37, 99, 235),        # 蓝色
}

RISK_LABELS = {
    "critical": "严重",
    "high": "高风险",
    "medium": "中风险",
    "low": "低风险",
}


def annotate_page(
    image_path: str,
    risk_points: list[dict],
    output_path: str,
) -> str:
    """在页面图片上标注风险点。

    Args:
        image_path: 原始页面图片路径
        risk_points: 该页的风险点列表，每个包含:
            - category: critical/high/medium/low
            - description: 风险描述
            - location: {page, y_pct, height_pct} (可选，用于定位)
        output_path: 输出图片路径

    Returns:
        标注后的图片路径
    """
    img = Image.open(image_path)
    draw = ImageDraw.Draw(img, "RGBA")
    img_w, img_h = img.size

    # 在图片顶部绘制风险统计条
    y_offset = 8
    for i, risk in enumerate(risk_points):
        category = risk.get("category", "low")
        color = RISK_COLORS.get(category, (100, 100, 100))
        desc = risk.get("description", "")
        label = f"⚠ {RISK_LABELS.get(category, '未知')}: {desc}"

        # 绘制半透明背景条
        bar_height = 28
        draw.rectangle(
            [(0, y_offset), (img_w, y_offset + bar_height)],
            fill=(*color, 180),
        )
        # 绘制文字
        try:
            font = ImageFont.truetype("arial.ttf", 16)
        except Exception:
            font = ImageFont.load_default()
        draw.text((12, y_offset + 5), label[:80], fill=(255, 255, 255), font=font)
        y_offset += bar_height + 2

    img.save(output_path, "PNG")
    logger.info(f"已标注风险点 {len(risk_points)} 个: {output_path}")
    return output_path


def annotate_all_pages(
    page_images: list[str],
    risk_points_by_page: dict[int, list[dict]],
    output_dir: str,
) -> list[str]:
    """批量为所有页面标注风险点。

    Args:
        page_images: 页面图片路径列表
        risk_points_by_page: {page_index: [risk_points]}
        output_dir: 输出目录

    Returns:
        标注后的图片路径列表
    """
    os.makedirs(output_dir, exist_ok=True)
    annotated = []

    for i, img_path in enumerate(page_images):
        risks = risk_points_by_page.get(i, [])
        basename = os.path.basename(img_path)
        out_path = os.path.join(output_dir, f"annotated_{basename}")
        annotate_page(img_path, risks, out_path)
        annotated.append(out_path)

    return annotated
