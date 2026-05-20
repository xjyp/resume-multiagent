"""文档页面渲染：将 .docx / .pdf 转为页面图片。"""
from __future__ import annotations

import logging
import os
import platform
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)


def render_document_pages(file_path: str, output_dir: str, dpi: int = 200) -> list[str]:
    """将文档的每一页渲染为 PNG 图片。

    对于 PDF：直接用 pdf2image 转换。
    对于 DOCX：先转 PDF，再转图片。

    Returns:
        PNG 图片路径列表
    """
    os.makedirs(output_dir, exist_ok=True)
    ext = Path(file_path).suffix.lower()

    if ext == ".pdf":
        pdf_path = file_path
    elif ext == ".docx":
        pdf_path = _docx_to_pdf(file_path, output_dir)
    else:
        raise ValueError(f"不支持的文件格式: {ext}")

    return _pdf_to_images(pdf_path, output_dir, dpi)


def _docx_to_pdf(docx_path: str, output_dir: str) -> str:
    """用 LibreOffice headless 将 DOCX 转为 PDF。"""
    abs_path = str(Path(docx_path).resolve())
    pdf_name = Path(docx_path).stem + ".pdf"
    pdf_path = os.path.join(output_dir, pdf_name)

    if os.path.exists(pdf_path):
        return pdf_path

    if platform.system() == "Windows":
        # Windows: 尝试用 COM 调用 Word
        try:
            return _docx_to_pdf_com(abs_path, pdf_path)
        except Exception:
            pass
        # 回退到 LibreOffice
        lo_path = _find_libreoffice_windows()
        if lo_path:
            return _run_libreoffice_convert(lo_path, abs_path, output_dir, pdf_name)
        raise RuntimeError(
            "Windows 上需要安装 Microsoft Word 或 LibreOffice 才能转换 DOCX"
        )
    else:
        return _run_libreoffice_convert("libreoffice", abs_path, output_dir, pdf_name)


def _docx_to_pdf_com(docx_path: str, pdf_path: str) -> str:
    """Windows COM: 用 Word 导出 PDF。"""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        word = win32com.client.Dispatch("Word.Application")
        word.Visible = False
        doc = word.Documents.Open(docx_path)
        doc.ExportAsFixedFormat(pdf_path, 17)  # 17 = wdExportFormatPDF
        doc.Close(False)
        word.Quit()
        return pdf_path
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _find_libreoffice_windows() -> str | None:
    """在 Windows 上查找 LibreOffice 可执行文件。"""
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _run_libreoffice_convert(
    lo_path: str, input_path: str, output_dir: str, expected_name: str
) -> str:
    """用 LibreOffice headless 转换文件。"""
    result = subprocess.run(
        [lo_path, "--headless", "--convert-to", "pdf", "--outdir", output_dir, input_path],
        capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"LibreOffice 转换失败: {result.stderr}")

    pdf_path = os.path.join(output_dir, expected_name)
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF 未生成: {pdf_path}")
    return pdf_path


def _pdf_to_images(pdf_path: str, output_dir: str, dpi: int) -> list[str]:
    """用 PyMuPDF (fitz) 将 PDF 转为 PNG 列表。"""
    import fitz

    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    doc = fitz.open(pdf_path)
    paths = []
    for i in range(len(doc)):
        page = doc.load_page(i)
        pix = page.get_pixmap(matrix=mat)
        filename = f"page_{i + 1:03d}.png"
        img_path = os.path.join(output_dir, filename)
        pix.save(img_path)
        paths.append(img_path)
        logger.info(f"已渲染页面 {i + 1}/{len(doc)}: {img_path}")
    doc.close()

    return paths
