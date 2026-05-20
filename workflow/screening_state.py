"""批量简历筛选工作流状态定义。"""
from __future__ import annotations

from typing import TypedDict


class ScreeningState(TypedDict, total=False):
    """批量简历筛选工作流状态。"""

    # 批次信息
    batch_id: str
    criteria: dict
    config: dict
    output_dir: str

    # 文件列表
    file_paths: list[str]
    filenames: list[str]

    # 当前处理的简历（循环状态）
    current_index: int
    total_files: int
    current_file_path: str
    current_filename: str

    # 当前简历提取数据
    full_text: str
    extracted_data: dict

    # 当前简历筛选结果
    screening_result: dict
    pass_fail: str
    score: int
    fail_reasons: list[str]
    current_resume_time: float  # 单份简历处理耗时（秒）

    # 累积结果
    results: list[dict]
    passed_count: int
    failed_count: int

    # 状态
    status: str  # pending/running/completed/failed
    error: str


class PerResumeResult(TypedDict, total=False):
    """单份简历处理结果（工作线程返回值）。"""
    index: int
    filename: str
    file_path: str
    extracted_data: dict
    screening_result: dict
    pass_fail: str       # "pass" or "fail"
    score: int
    fail_reasons: list[str]
    screening_time: float
    error: str


def create_initial_screening_state(
    batch_id: str,
    criteria: dict,
    file_paths: list[str],
    filenames: list[str],
    config: dict,
    output_dir: str,
) -> ScreeningState:
    return ScreeningState(
        batch_id=batch_id,
        criteria=criteria,
        config=config,
        output_dir=output_dir,
        file_paths=file_paths,
        filenames=filenames,
        current_index=0,
        total_files=len(file_paths),
        current_file_path=file_paths[0] if file_paths else "",
        current_filename=filenames[0] if filenames else "",
        full_text="",
        extracted_data={},
        screening_result={},
        pass_fail="",
        score=0,
        fail_reasons=[],
        current_resume_time=0.0,
        results=[],
        passed_count=0,
        failed_count=0,
        status="running",
        error="",
    )
