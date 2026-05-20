"""审查模式工厂：根据 review_mode 选择配置。"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

MODE_CONFIG = {
    "resume": {
        "label": "HR提效·简历审查",
        "icon": "user-check",
        "description": "自动审查简历中的错别字、格式问题、逻辑漏洞、敏感信息泄露",
        "accept_types": [".docx", ".pdf"],
        "max_file_size_mb": 10,
    },
}


def get_mode_config(review_mode: str = "resume") -> dict:
    """获取审查模式配置。"""
    return MODE_CONFIG.get(review_mode, MODE_CONFIG["resume"])


def get_all_modes() -> list[dict]:
    """获取所有审查模式列表。"""
    return [
        {"key": k, **v}
        for k, v in MODE_CONFIG.items()
    ]
