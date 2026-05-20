"""通义千问 API 客户端，基于 DashScope OpenAI 兼容接口。"""

import base64
import json
import logging
import os
import time

from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


class QwenClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY", "")
        self.base_url = base_url or DEFAULT_BASE_URL
        if not self.api_key or self.api_key == "sk-your-api-key-here":
            raise ValueError(
                "请设置 DASHSCOPE_API_KEY 环境变量，或在 .env 文件中配置"
            )
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)

    def call_text_model(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str = "qwen-plus",
        temperature: float = 0.7,
        max_tokens: int = 4096,
        response_format: dict | None = None,
        max_retries: int = 3,
    ) -> str:
        """调用文本模型（如 qwen-plus）。"""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        return self._call_with_retry(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
            max_retries=max_retries,
        )

    def call_vision_model(
        self,
        image_path: str | None = None,
        image_base64: str | None = None,
        text_prompt: str = "",
        model: str = "qwen-vl-plus",
        temperature: float = 0.3,
        max_tokens: int = 2048,
        response_format: dict | None = None,
        max_retries: int = 3,
    ) -> str:
        """调用视觉模型（如 qwen-vl-plus）。

        必须提供 image_path 或 image_base64 其中之一。
        """
        if image_path and not image_base64:
            with open(image_path, "rb") as f:
                image_base64 = base64.b64encode(f.read()).decode("utf-8")

        image_url = f"data:image/png;base64,{image_base64}"

        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_url}},
                    {"type": "text", "text": text_prompt},
                ],
            }
        ]

        return self._call_with_retry(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
            max_retries=max_retries,
        )

    def _call_with_retry(
        self,
        messages: list,
        model: str,
        temperature: float,
        max_tokens: int,
        response_format: dict | None = None,
        max_retries: int = 3,
    ) -> str:
        last_error = None
        for attempt in range(max_retries):
            try:
                kwargs = {
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }
                if response_format:
                    kwargs["response_format"] = response_format

                response = self.client.chat.completions.create(**kwargs)
                return response.choices[0].message.content
            except Exception as e:
                last_error = e
                wait = 2 ** attempt
                logger.warning(
                    f"API 调用失败 (尝试 {attempt + 1}/{max_retries}): {e}，"
                    f"等待 {wait}s 后重试"
                )
                time.sleep(wait)

        raise RuntimeError(f"API 调用失败，已达最大重试次数: {last_error}")


def parse_json_response(text: str) -> dict:
    """从模型输出中提取 JSON，兼容 markdown 代码块包裹的情况。"""
    text = text.strip()

    # 尝试提取 ```json ... ``` 代码块
    if "```json" in text:
        start = text.index("```json") + 7
        end = text.index("```", start)
        text = text[start:end].strip()
    elif "```" in text:
        start = text.index("```") + 3
        end = text.index("```", start)
        text = text[start:end].strip()

    return json.loads(text)
