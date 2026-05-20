"""批量简历筛选工作流：ThreadPoolExecutor 并发处理每份简历。"""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from langgraph.graph import StateGraph, START, END

from workflow.screening_state import ScreeningState, PerResumeResult, create_initial_screening_state
from agents.resume_parser_agent import ResumeParserAgent
from agents.screening_agent import ScreeningAgent, POSITION_SECTION_TEMPLATE
from utils.doc_parser import parse_document
from utils.qwen_client import QwenClient, parse_json_response

logger = logging.getLogger(__name__)

# ── 全局共享 LLM 客户端（线程安全，复用连接池） ──
_shared_client: QwenClient | None = None
_client_lock = threading.Lock()


def _get_client() -> QwenClient:
    global _shared_client
    if _shared_client is None:
        with _client_lock:
            if _shared_client is None:
                _shared_client = QwenClient()
    return _shared_client


# ── 精简合并 prompt（减少输出 token 数） ──

_COMBINED_PROMPT = """你是一位专业的HR简历分析专家。请同时完成以下两项任务：

任务一：从简历文本中提取结构化信息
任务二：根据筛选标准评估候选人

当前日期: {current_date}

## 简历文本:
{full_text}

## 筛选标准:
{criteria_json}

{position_section}

## 输出格式（纯JSON）
{{
  "extracted": {{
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
  }},
  "screening": {{
    "pass": true或false,
    "score": 0到100的整数,
    "match_details": {{
      "internship_requirement": "met 或 not_met 或 not_required",
      "work_experience_requirement": "met 或 not_met 或 not_required",
      "min_work_years": "met 或 not_met 或 not_required",
      "university_tier": "met 或 not_met 或 not_required",
      "first_degree_tier": "met 或 not_met 或 not_required",
      "highest_degree_tier": "met 或 not_met 或 not_required",
      "min_education": "met 或 not_met 或 not_required",
      "keyword_match": ["匹配到的关键词列表"]
    }},
    "fail_reasons": ["不满足的原因1", "不满足的原因2"],
    "strengths": ["优势1", "优势2"],
    "summary": "一句话评价"
  }}
}}

重要：
- work_years 请根据工作经历计算总年数，没有工作经历则为 0
- first_degree 是指最早获得的全日制学历（通常是本科或大专），highest_degree 是指最高学历
- tier 请根据国内985/211高校名单判断，不在名单内的填"普通"，海外高校填"海外"
- 如果简历只有一段教育经历，则 first_degree 和 highest_degree 可能是同一个
- score 反映候选人与岗位/筛选标准的匹配度，60分以上表示基本合格
- pass 应根据筛选标准严格判断
- 如果筛选标准中某项为 optional 或未设置，对应 match_details 填 not_required
- 只输出 JSON"""


# ── 单份简历处理函数（线程安全，一次 LLM 调用） ──

def _process_single_resume(
    index: int,
    file_path: str,
    filename: str,
    criteria: dict,
    cancel_event: threading.Event | None = None,
) -> dict:
    """处理单份简历：解析 → (提取+评估) 合并调用。"""
    start = time.time()

    result: dict = {
        "index": index,
        "filename": filename,
        "file_path": file_path,
        "extracted_data": {},
        "screening_result": {},
        "pass_fail": "fail",
        "score": 0,
        "fail_reasons": [],
        "screening_time": 0.0,
        "error": "",
    }

    if cancel_event and cancel_event.is_set():
        result["error"] = "已取消"
        return result

    # Step 1: 解析文档
    try:
        parsed = parse_document(file_path)
        full_text = parsed.get("full_text", "")
    except Exception as e:
        logger.error(f"[解析简历] 失败 {filename}: {e}")
        result["error"] = f"解析 {filename} 失败: {e}"
        result["screening_result"] = {"error": str(e)}
        result["screening_time"] = round(time.time() - start)
        return result

    if not full_text:
        result["screening_time"] = round(time.time() - start)
        return result

    if cancel_event and cancel_event.is_set():
        result["error"] = "已取消"
        result["screening_time"] = round(time.time() - start)
        return result

    # Step 2: 合并 LLM 调用（复用共享客户端）
    try:
        client = _get_client()

        position_section = ""
        if criteria.get("position_name"):
            position_section = POSITION_SECTION_TEMPLATE.format(
                position_name=criteria.get("position_name", ""),
                position_description=criteria.get("position_description", ""),
                required_skills=json.dumps(criteria.get("required_skills", []), ensure_ascii=False),
                preferred_skills=json.dumps(criteria.get("preferred_skills", []), ensure_ascii=False),
            )

        prompt = _COMBINED_PROMPT.format(
            current_date=time.strftime("%Y年%m月%d日"),
            full_text=full_text[:10000],
            criteria_json=json.dumps(criteria, ensure_ascii=False),
            position_section=position_section,
        )

        response = client.call_text_model(
            system_prompt="你是HR简历分析专家，只输出纯JSON。",
            user_prompt=prompt,
            model="qwen-plus",
            temperature=0.1,
            max_tokens=6144,
            response_format={"type": "json_object"},
        )

        combined = parse_json_response(response)

    except Exception as e:
        logger.error(f"[合并分析] 失败 {filename}: {e}")
        result["screening_result"] = {"error": str(e)}
        result["screening_time"] = round(time.time() - start)
        return result

    # Step 3: 标准化提取结果
    extracted = combined.get("extracted", {})
    extracted = ResumeParserAgent._normalize_static(extracted)
    result["extracted_data"] = extracted

    # Step 4: 确定性预检（覆盖 LLM 评估）
    precheck_fail = ScreeningAgent._precheck_static(extracted, criteria)

    if precheck_fail:
        logger.info(f"[合并分析] 预检未通过 {filename}: {precheck_fail}")
        result["screening_result"] = {
            "pass": False,
            "score": 0,
            "match_details": ScreeningAgent._build_match_details_static(extracted, criteria),
            "fail_reasons": precheck_fail,
            "strengths": [],
            "summary": "未通过基本条件筛选",
        }
        result["pass_fail"] = "fail"
        result["fail_reasons"] = precheck_fail
    else:
        screening = combined.get("screening", {})
        screening.setdefault("pass", False)
        screening.setdefault("score", 0)
        screening.setdefault("match_details", {})
        screening.setdefault("fail_reasons", [])
        screening.setdefault("strengths", [])
        screening.setdefault("summary", "")
        result["screening_result"] = screening
        result["pass_fail"] = "pass" if screening.get("pass", False) else "fail"
        result["score"] = screening.get("score", 0)
        result["fail_reasons"] = screening.get("fail_reasons", [])

    logger.info(
        f"[筛选结果] ({index + 1}) {filename}: "
        f"{result['pass_fail']} (score={result['score']})"
    )

    result["screening_time"] = round(time.time() - start)
    return result


# ── 并发编排 ──

def run_screening_workflow(
    batch_id: str,
    criteria: dict,
    file_paths: list[str],
    filenames: list[str],
    config: dict,
    output_dir: str,
    progress_callback=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """运行批量简历筛选工作流（ThreadPoolExecutor 并发）。"""

    def _progress(stage: str, pct: int, detail: str = ""):
        if progress_callback:
            progress_callback(stage, pct, detail)

    total = len(file_paths)
    _progress("准备筛选", 5, f"共 {total} 份简历待筛选")

    screening_cfg = config.get("screening", {})
    max_workers = screening_cfg.get("max_workers", 5)

    completed_count = 0
    progress_lock = threading.Lock()
    results: list[dict | None] = [None] * total

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {}
        for idx in range(total):
            future = executor.submit(
                _process_single_resume,
                index=idx,
                file_path=file_paths[idx],
                filename=filenames[idx],
                criteria=criteria,
                cancel_event=cancel_event,
            )
            futures[future] = idx

        for future in as_completed(futures):
            idx = futures[future]

            if cancel_event and cancel_event.is_set():
                for f, i in futures.items():
                    if not f.done():
                        f.cancel()
                break

            try:
                results[idx] = future.result()
            except Exception as e:
                results[idx] = {
                    "index": idx,
                    "filename": filenames[idx],
                    "file_path": file_paths[idx],
                    "extracted_data": {},
                    "screening_result": {"pass": False, "score": 0, "fail_reasons": [str(e)]},
                    "pass_fail": "fail",
                    "score": 0,
                    "fail_reasons": [str(e)],
                    "screening_time": 0,
                    "error": f"线程执行异常: {e}",
                }

            with progress_lock:
                completed_count += 1
                pct = int(10 + (completed_count / max(total, 1)) * 85)
                _progress("筛选中", pct, f"({completed_count}/{total}) 已完成")

    final_results = [r for r in results if r is not None]
    passed_count = sum(1 for r in final_results if r.get("pass_fail") == "pass")
    failed_count = sum(1 for r in final_results if r.get("pass_fail") == "fail")

    cancelled = cancel_event is not None and cancel_event.is_set()
    if not cancelled:
        _progress("筛选完成", 100, f"共 {total} 份, 通过 {passed_count}, 未通过 {failed_count}")
    logger.info(
        f"[批次{'取消' if cancelled else '完成'}] "
        f"总计={total}, 已处理={len(final_results)}, 通过={passed_count}, 未通过={failed_count}"
    )

    return {
        "batch_id": batch_id,
        "criteria": criteria,
        "config": config,
        "output_dir": output_dir,
        "file_paths": file_paths,
        "filenames": filenames,
        "total_files": total,
        "results": final_results,
        "passed_count": passed_count,
        "failed_count": failed_count,
        "status": "cancelled" if cancelled else "completed",
        "error": "",
    }


# ── Agent 静态方法（避免实例化开销） ──
# 将 normalize/precheck 提取为纯函数，供 _process_single_resume 直接调用

def _static_normalize(data: dict) -> dict:
    defaults = {
        "name": "", "contact": {"email": "", "phone": "", "other": ""},
        "education": [],
        "first_degree": {"university": "", "tier": "普通", "degree": "", "major": ""},
        "highest_education": "",
        "highest_degree": {"university": "", "tier": "普通", "degree": "", "major": ""},
        "first_degree_tier": "普通", "highest_degree_tier": "普通",
        "internship_experience": [], "has_internship": "no",
        "work_experience": [], "has_work_experience": "no",
        "work_years": 0.0, "company_names": [], "skills": [], "summary": "",
    }
    for key, default in defaults.items():
        if key not in data:
            data[key] = default
    data["has_internship"] = "yes" if data["has_internship"] in ("yes", "Yes", True) else "no"
    data["has_work_experience"] = "yes" if data["has_work_experience"] in ("yes", "Yes", True) else "no"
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


def _static_precheck(data: dict, criteria: dict) -> list[str]:
    reasons = []
    tier_order = {"985": 3, "211": 2, "普通": 1, "海外": 2}
    first_tier = criteria.get("first_degree_tier", "any")
    if first_tier != "any":
        ct = data.get("first_degree_tier", "普通")
        if tier_order.get(ct, 0) < tier_order.get(first_tier, 0):
            reasons.append(f"第一学历院校层级不满足: 要求{first_tier}，实际{ct}")
    highest_tier = criteria.get("highest_degree_tier", "any")
    if highest_tier != "any":
        ct = data.get("highest_degree_tier", "普通")
        if tier_order.get(ct, 0) < tier_order.get(highest_tier, 0):
            reasons.append(f"最高学历院校层级不满足: 要求{highest_tier}，实际{ct}")
    min_edu = criteria.get("min_education", "")
    if min_edu:
        edu_order = {"大专": 1, "本科": 2, "硕士": 3, "博士": 4}
        ce = data.get("highest_education", "")
        if edu_order.get(ce, 0) < edu_order.get(min_edu, 0):
            reasons.append(f"学历不满足: 要求{min_edu}及以上，实际{ce or '未知'}")
    min_years = criteria.get("min_work_years", 0)
    if min_years and min_years > 0:
        cy = data.get("work_years", 0)
        if cy < min_years:
            reasons.append(f"工作年限不满足: 要求{min_years}年，实际{cy}年")
    if criteria.get("internship_required") == "required":
        if data.get("has_internship") != "yes":
            reasons.append("要求有实习经历，但简历中未发现")
    if criteria.get("work_experience_required") == "required":
        if data.get("has_work_experience") != "yes":
            reasons.append("要求有工作经历，但简历中未发现")
    return reasons


def _static_build_match_details(data: dict, criteria: dict) -> dict:
    return {
        "internship_requirement": "not_met" if criteria.get("internship_required") == "required" else "not_required",
        "work_experience_requirement": "not_met" if criteria.get("work_experience_required") == "required" else "not_required",
        "min_work_years": "not_met" if criteria.get("min_work_years", 0) > 0 else "not_required",
        "first_degree_tier": "not_met" if criteria.get("first_degree_tier", "any") != "any" else "not_required",
        "highest_degree_tier": "not_met" if criteria.get("highest_degree_tier", "any") != "any" else "not_required",
        "min_education": "not_met" if criteria.get("min_education", "") else "not_required",
        "keyword_match": [],
    }


# 挂载为 Agent 静态方法（保持兼容）
ResumeParserAgent._normalize_static = staticmethod(_static_normalize)
ScreeningAgent._precheck_static = staticmethod(_static_precheck)
ScreeningAgent._build_match_details_static = staticmethod(_static_build_match_details)


# ── 串行模式（备用） ──

def build_screening_graph(config: dict, progress_callback=None) -> StateGraph:
    """构建串行批量简历筛选工作流（备用）。"""

    def _progress(stage: str, pct: int, detail: str = ""):
        if progress_callback:
            progress_callback(stage, pct, detail)

    def init_batch_node(state: ScreeningState) -> dict:
        _progress("准备筛选", 5, f"共 {state['total_files']} 份简历待筛选")
        return {}

    def parse_resume_node(state: ScreeningState) -> dict:
        _resume_start = time.time()
        idx = state["current_index"]
        total = state["total_files"]
        file_path = state["file_paths"][idx]
        filename = state["filenames"][idx]
        pct = int(10 + (idx / max(total, 1)) * 80)
        _progress("解析简历", pct, f"({idx + 1}/{total}) {filename}")
        try:
            parsed = parse_document(file_path)
            full_text = parsed.get("full_text", "")
            return {
                "current_file_path": file_path, "current_filename": filename,
                "full_text": full_text, "extracted_data": {}, "screening_result": {},
                "current_resume_time": time.time() - _resume_start,
            }
        except Exception as e:
            logger.error(f"[解析简历] 失败 {filename}: {e}")
            return {
                "current_file_path": file_path, "current_filename": filename,
                "full_text": "", "extracted_data": {},
                "screening_result": {"error": str(e)},
                "current_resume_time": time.time() - _resume_start,
                "error": f"解析 {filename} 失败: {e}",
            }

    def extract_info_node(state: ScreeningState) -> dict:
        full_text = state.get("full_text", "")
        filename = state.get("current_filename", "")
        if not full_text:
            logger.warning(f"[提取信息] 跳过空文本: {filename}")
            return {"extracted_data": {}}
        try:
            client = QwenClient()
            parser = ResumeParserAgent(client)
            extracted = parser.extract_resume_info(full_text)
            return {"extracted_data": extracted}
        except Exception as e:
            logger.error(f"[提取信息] 失败 {filename}: {e}")
            return {"extracted_data": {"error": str(e)}}

    def evaluate_node(state: ScreeningState) -> dict:
        extracted = state.get("extracted_data", {})
        criteria_ = state.get("criteria", {})
        filename = state.get("current_filename", "")
        if extracted.get("error"):
            return {
                "screening_result": {"pass": False, "score": 0, "fail_reasons": [extracted["error"]]},
                "pass_fail": "fail", "score": 0, "fail_reasons": [extracted["error"]],
            }
        try:
            client = QwenClient()
            agent = ScreeningAgent(client)
            result = agent.evaluate_resume(extracted, criteria_)
            passed = result.get("pass", False)
            return {
                "screening_result": result,
                "pass_fail": "pass" if passed else "fail",
                "score": result.get("score", 0),
                "fail_reasons": result.get("fail_reasons", []),
            }
        except Exception as e:
            logger.error(f"[筛选评估] 失败 {filename}: {e}")
            return {
                "screening_result": {"pass": False, "score": 0, "fail_reasons": [str(e)]},
                "pass_fail": "fail", "score": 0, "fail_reasons": [str(e)],
            }

    def save_result_node(state: ScreeningState) -> dict:
        idx = state["current_index"]
        results_ = list(state.get("results", []))
        passed_count_ = state.get("passed_count", 0)
        failed_count_ = state.get("failed_count", 0)
        result_entry = {
            "index": idx, "filename": state.get("current_filename", ""),
            "file_path": state.get("current_file_path", ""),
            "extracted_data": state.get("extracted_data", {}),
            "screening_result": state.get("screening_result", {}),
            "pass_fail": state.get("pass_fail", "fail"), "score": state.get("score", 0),
            "fail_reasons": state.get("fail_reasons", []),
            "screening_time": round(state.get("current_resume_time", 0)),
        }
        results_.append(result_entry)
        if state.get("pass_fail") == "pass":
            passed_count_ += 1
        else:
            failed_count_ += 1
        logger.info(f"[筛选结果] ({idx + 1}/{state['total_files']}) {result_entry['filename']}: {state.get('pass_fail')} (score={state.get('score', 0)})")
        return {"results": results_, "passed_count": passed_count_, "failed_count": failed_count_}

    def finalize_batch_node(state: ScreeningState) -> dict:
        total_ = state.get("total_files", 0)
        passed_ = state.get("passed_count", 0)
        failed_ = state.get("failed_count", 0)
        _progress("筛选完成", 100, f"共 {total_} 份, 通过 {passed_}, 未通过 {failed_}")
        logger.info(f"[批次完成] 总计={total_}, 通过={passed_}, 未通过={failed_}")
        return {"status": "completed"}

    def should_continue(state: ScreeningState) -> str:
        return "next" if state["current_index"] + 1 < state["total_files"] else "finalize"

    def advance_to_next(state: ScreeningState) -> dict:
        idx = state["current_index"] + 1
        fps = state["file_paths"]
        fns = state["filenames"]
        return {
            "current_index": idx,
            "current_file_path": fps[idx] if idx < len(fps) else "",
            "current_filename": fns[idx] if idx < len(fns) else "",
        }

    graph = StateGraph(ScreeningState)
    graph.add_node("init_batch", init_batch_node)
    graph.add_node("parse_resume", parse_resume_node)
    graph.add_node("extract_info", extract_info_node)
    graph.add_node("evaluate", evaluate_node)
    graph.add_node("save_result", save_result_node)
    graph.add_node("advance", advance_to_next)
    graph.add_node("finalize_batch", finalize_batch_node)
    graph.add_edge(START, "init_batch")
    graph.add_edge("init_batch", "parse_resume")
    graph.add_edge("parse_resume", "extract_info")
    graph.add_edge("extract_info", "evaluate")
    graph.add_edge("evaluate", "save_result")
    graph.add_conditional_edges("save_result", should_continue, {"next": "advance", "finalize": "finalize_batch"})
    graph.add_edge("advance", "parse_resume")
    graph.add_edge("finalize_batch", END)
    return graph
