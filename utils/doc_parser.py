"""文档解析：从 .docx / .pdf 提取结构化文本和元数据。"""
from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def parse_document(file_path: str) -> dict:
    """根据文件类型自动选择解析器。"""
    ext = Path(file_path).suffix.lower()
    if ext == ".docx":
        return parse_docx(file_path)
    elif ext == ".pdf":
        return parse_pdf(file_path)
    else:
        raise ValueError(f"不支持的文件格式: {ext}，仅支持 .docx 和 .pdf")


def parse_docx(file_path: str) -> dict:
    """用 python-docx 提取段落、表格、样式信息。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document(file_path)

    sections = []
    current_section = _new_section(0, "正文")
    full_text_parts = []

    for i, para in enumerate(doc.paragraphs):
        text = para.text.strip()
        if not text:
            continue

        style_name = para.style.name if para.style else "Normal"
        alignment = _alignment_str(para.alignment)

        # 判断是否是新章节（标题样式）
        if style_name and ("Heading" in style_name or "标题" in style_name):
            if current_section["paragraphs"]:
                sections.append(current_section)
            heading_level = 1
            try:
                heading_level = int(style_name.replace("Heading ", "").replace("标题 ", "").strip() or "1")
            except ValueError:
                pass
            current_section = _new_section(len(sections), text, heading_level=heading_level)
            current_section["paragraphs"].append({
                "para_id": i,
                "text": text,
                "style": style_name,
                "alignment": alignment,
                "role": "heading",
            })
            full_text_parts.append(text)
            continue

        # 判断角色
        role = _infer_para_role(text, style_name)

        current_section["paragraphs"].append({
            "para_id": i,
            "text": text,
            "style": style_name,
            "alignment": alignment,
            "role": role,
        })
        full_text_parts.append(text)

    # 添加最后一个 section
    if current_section["paragraphs"]:
        sections.append(current_section)

    # 提取表格
    for t_idx, table in enumerate(doc.tables):
        rows = []
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            rows.append(cells)
        if rows and any(any(c for c in row) for row in rows):
            # 把表格附加到最近的 section
            if sections:
                sections[-1]["tables"].append({
                    "table_id": t_idx,
                    "rows": rows,
                    "row_count": len(rows),
                    "col_count": len(rows[0]) if rows else 0,
                })

    full_text = "\n".join(full_text_parts)

    return {
        "filename": os.path.basename(file_path),
        "file_type": "docx",
        "total_pages": len(doc.sections) if doc.sections else 1,
        "sections": sections,
        "full_text": full_text,
        "total_paragraphs": len(doc.paragraphs),
        "total_tables": len(doc.tables),
    }


def parse_pdf(file_path: str) -> dict:
    """用 pdfplumber 提取每页文本和表格。"""
    import pdfplumber

    sections = []
    full_text_parts = []

    with pdfplumber.open(file_path) as pdf:
        for page_idx, page in enumerate(pdf.pages):
            page_text = page.extract_text() or ""
            page_tables = page.extract_tables() or []

            paragraphs = []
            para_id = 0
            for line in page_text.split("\n"):
                line = line.strip()
                if line:
                    paragraphs.append({
                        "para_id": para_id,
                        "text": line,
                        "style": "Normal",
                        "page": page_idx + 1,
                    })
                    para_id += 1
                    full_text_parts.append(line)

            tables = []
            for t_idx, table in enumerate(page_tables):
                if table and len(table) > 0:
                    tables.append({
                        "table_id": t_idx,
                        "rows": table,
                        "row_count": len(table),
                        "col_count": len(table[0]) if table else 0,
                    })

            sections.append({
                "section_id": page_idx,
                "title": f"第 {page_idx + 1} 页",
                "heading_level": 0,
                "paragraphs": paragraphs,
                "tables": tables,
            })

    return {
        "filename": os.path.basename(file_path),
        "file_type": "pdf",
        "total_pages": len(sections),
        "sections": sections,
        "full_text": "\n".join(full_text_parts),
        "total_paragraphs": sum(len(s["paragraphs"]) for s in sections),
        "total_tables": sum(len(s["tables"]) for s in sections),
    }


def _new_section(idx: int, title: str, heading_level: int = 0) -> dict:
    return {
        "section_id": idx,
        "title": title,
        "heading_level": heading_level,
        "paragraphs": [],
        "tables": [],
    }


def _alignment_str(alignment) -> str:
    if alignment is None:
        return "left"
    mapping = {
        WD_ALIGN_PARAGRAPH.LEFT: "left",
        WD_ALIGN_PARAGRAPH.CENTER: "center",
        WD_ALIGN_PARAGRAPH.RIGHT: "right",
        WD_ALIGN_PARAGRAPH.JUSTIFY: "justify",
    }
    return mapping.get(alignment, "left")


def _infer_para_role(text: str, style: str) -> str:
    """根据内容推断段落角色。"""
    if not text:
        return "empty"
    # 短文本 + 居中 → 可能是标题/姓名
    if len(text) <= 20 and style in ("Title", "Subtitle"):
        return "title"
    # 列表项
    if text.startswith(("•", "-", "·", "►", "●", "○", "◆")) or any(
        text.startswith(f"{i}.") for i in range(1, 10)
    ):
        return "list_item"
    # 联系方式
    if any(kw in text for kw in ["@", "电话", "手机", "邮箱", "email", "tel", "http", "www"]):
        return "contact"
    # 日期/时间
    if any(kw in text for kw in ["20", "19", "年", "月", "至今", "present"]):
        if len(text) <= 30:
            return "date"
    return "body"
