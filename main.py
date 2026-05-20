"""HR 文档审查机器人 - CLI 入口。"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import yaml
from dotenv import load_dotenv
from rich.console import Console
from rich.logging import RichHandler
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from workflow.review_graph import run_review_workflow

load_dotenv()
console = Console()


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(message)s",
        handlers=[RichHandler(console=console, show_time=True, show_path=False)],
    )


def load_config(config_path: str) -> dict:
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


MODE_LABELS = {
    "resume": "HR 简历审查",
}


def main():
    parser = argparse.ArgumentParser(
        description="HR 文档审查机器人 — AI 自动审查文档中的错别字、格式问题、逻辑漏洞"
    )
    parser.add_argument("file", nargs="?", default=None, help="待审查的文件路径 (.docx/.pdf)")
    parser.add_argument("--mode", default="resume", choices=["resume"],
                        help="审查模式 (default: resume)")
    parser.add_argument("-o", "--output", default="./output", help="输出目录")
    parser.add_argument("-c", "--config", default="config.yaml", help="配置文件路径")
    parser.add_argument("-v", "--verbose", action="store_true", help="详细日志")
    parser.add_argument("--serve", action="store_true", help="启动 Web 服务")
    parser.add_argument("--port", type=int, default=8000, help="Web 服务端口 (default: 8000)")
    args = parser.parse_args()

    setup_logging(args.verbose)

    # Web 服务模式
    if args.serve:
        import uvicorn
        console.print(Panel(
            "[bold]HR 文档审查机器人 Web 服务[/bold]\n\n"
            f"地址: [cyan]http://localhost:{args.port}[/cyan]\n"
            f"API 文档: [cyan]http://localhost:{args.port}/docs[/cyan]",
            title="Starting Server",
            border_style="green",
        ))
        uvicorn.run("server.app:app", host="0.0.0.0", port=args.port, reload=args.verbose)
        return

    if not args.file:
        console.print("[red]请提供待审查的文件路径，或使用 --serve 启动 Web 服务[/red]")
        parser.print_help()
        sys.exit(1)

    file_path = Path(args.file)
    if not file_path.exists():
        console.print(f"[red]文件不存在: {file_path}[/red]")
        sys.exit(1)

    ext = file_path.suffix.lower()
    if ext not in (".docx", ".pdf"):
        console.print(f"[red]不支持的文件格式: {ext}，仅支持 .docx 和 .pdf[/red]")
        sys.exit(1)

    # 加载配置
    config_path = Path(args.config)
    if not config_path.exists():
        console.print(f"[red]配置文件不存在: {config_path}[/red]")
        sys.exit(1)
    config = load_config(str(config_path))

    # 创建输出目录
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = str(Path(args.output) / f"review_{timestamp}")
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    mode_label = MODE_LABELS.get(args.mode, args.mode)
    console.print(Panel(
        f"[bold]HR 文档审查机器人[/bold]\n\n"
        f"文件: [cyan]{file_path}[/cyan]\n"
        f"模式: [cyan]{mode_label}[/cyan]\n"
        f"输出: [cyan]{output_dir}[/cyan]",
        title="Document Review",
        border_style="blue",
    ))

    # 运行审查工作流
    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
        ) as progress:
            task = progress.add_task("审查文档中...", total=None)

            def _progress_cb(stage, pct, detail=""):
                progress.update(task, description=f"{stage} ({pct}%) — {detail}" if detail else f"{stage} ({pct}%)")

            final_state = run_review_workflow(
                file_path=str(file_path),
                review_mode=args.mode,
                config=config,
                output_dir=output_dir,
                progress_callback=_progress_cb,
            )
            progress.update(task, completed=True)

        _print_results(final_state, output_dir)

    except KeyboardInterrupt:
        console.print("\n[yellow]用户中断[/yellow]")
    except Exception as e:
        console.print(f"\n[red]错误: {e}[/red]")
        if args.verbose:
            console.print_exception()
        sys.exit(1)


def _print_results(state: dict, output_dir: str) -> None:
    """显示审查结果。"""
    console.print("\n")
    console.print(Panel("[bold green]文档审查完毕[/bold green]", border_style="green"))

    table = Table(title="审查结果")
    table.add_column("项目", style="cyan")
    table.add_column("值", style="white")

    table.add_row("状态", state.get("status", "unknown"))
    table.add_row("综合评分", str(state.get("overall_score", "N/A")))
    table.add_row("风险等级", state.get("overall_risk_level", "N/A"))

    risk_summary = state.get("risk_summary", {})
    if risk_summary:
        table.add_row("严重", str(risk_summary.get("critical", 0)))
        table.add_row("高风险", str(risk_summary.get("high", 0)))
        table.add_row("中风险", str(risk_summary.get("medium", 0)))
        table.add_row("低风险", str(risk_summary.get("low", 0)))

    table.add_row("风险点总数", str(len(state.get("risk_points", []))))
    table.add_row("页面图片", str(len(state.get("page_images", []))))
    table.add_row("标注图片", str(len(state.get("annotated_images", []))))
    table.add_row("输出目录", output_dir)

    console.print(table)

    # 报告
    report = state.get("report", {})
    if report:
        console.print(f"\n[bold]审查总结:[/bold] {report.get('summary', '')}")
        console.print(f"[bold]结论:[/bold] {report.get('conclusion', '')}")

        recs = report.get("recommendations", [])
        if recs:
            console.print("\n[bold]改进建议:[/bold]")
            for i, rec in enumerate(recs, 1):
                console.print(f"  {i}. {rec}")

    # 维度评分
    dim_scores = state.get("dimension_scores", {})
    if dim_scores:
        console.print("\n[bold]维度评分:[/bold]")
        for dim, score in dim_scores.items():
            bar = "█" * (score // 5) + "░" * (20 - score // 5)
            color = "green" if score >= 80 else "yellow" if score >= 60 else "red"
            console.print(f"  {dim:20s} [{color}]{bar}[/{color}] {score}")

    # 风险点列表
    risks = state.get("risk_points", [])
    if risks:
        console.print(f"\n[bold]风险点 ({len(risks)} 个):[/bold]")
        for rp in risks[:20]:
            cat = rp.get("category", "low")
            desc = rp.get("description", "")
            suggestion = rp.get("suggestion", "")
            color_map = {"critical": "red", "high": "orange3", "medium": "yellow", "low": "blue"}
            c = color_map.get(cat, "white")
            console.print(f"  [{c}]● {cat.upper()}[/{c}] {desc}")
            if suggestion:
                console.print(f"    → {suggestion}")
        if len(risks) > 20:
            console.print(f"  ... 还有 {len(risks) - 20} 个风险点")

    console.print(f"\n[bold green]输出目录: {output_dir}[/bold green]")


if __name__ == "__main__":
    main()
