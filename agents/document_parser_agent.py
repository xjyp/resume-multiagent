"""文档解析智能体：调用 doc_parser + doc_renderer 完成文档结构化提取和页面渲染。"""
from __future__ import annotations

import logging
import os

from utils.doc_parser import parse_document
from utils.doc_renderer import render_document_pages

logger = logging.getLogger(__name__)


class DocumentParserAgent:
    """非 LLM 智能体，负责文档解析和页面渲染。"""

    def __init__(self, output_dir: str = "./output"):
        self.output_dir = output_dir

    def parse(self, file_path: str) -> dict:
        """解析文档，返回结构化数据。"""
        logger.info(f"[文档解析] 开始解析: {file_path}")
        data = parse_document(file_path)
        logger.info(
            f"[文档解析] 完成: {data['total_pages']} 页, "
            f"{data['total_paragraphs']} 段落, "
            f"{data['total_tables']} 表格"
        )
        return data

    def render_pages(self, file_path: str, dpi: int = 200) -> list[str]:
        """将文档渲染为页面图片列表。"""
        pages_dir = os.path.join(self.output_dir, "pages")
        logger.info(f"[页面渲染] 开始: {file_path}, dpi={dpi}")
        paths = render_document_pages(file_path, pages_dir, dpi=dpi)
        logger.info(f"[页面渲染] 完成: {len(paths)} 页")
        return paths

    def run(self, file_path: str, dpi: int = 200) -> dict:
        """执行完整解析 + 渲染流程。"""
        data = self.parse(file_path)
        page_images = self.render_pages(file_path, dpi)
        return {
            "document_data": data,
            "full_text": data.get("full_text", ""),
            "file_type": data.get("file_type", ""),
            "total_pages": data.get("total_pages", 0),
            "page_images": page_images,
        }
