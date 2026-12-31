"""Run the existing DSA pipeline without exposing watchlists in public Actions logs."""

import contextlib
import json
import logging
import os
from datetime import date
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from types import SimpleNamespace


class ReportError(Exception):
    """A fixed message safe to show on the public run page."""


def brief_report(records):
    """Display evidence and risk; omit default action labels from the full template."""
    sections = [f"## 自选股技术摘要 · {date.today().isoformat()}"]
    for row in records:
        summary = row.get("analysis_summary")
        if not isinstance(summary, str) or not summary.strip():
            raise ReportError("报告缺少技术摘要。")
        label = f"{row.get('name', '')} ({row['code']})"
        lines = [f"### {label}", summary]
        for key, title in (("technical_analysis", "技术面"), ("risk_warning", "风险")):
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                lines.append(f"**{title}** {value}")
        sections.append("\n\n".join(lines))
    return "\n\n".join(sections)


def verify_analysis(output, status, db_path, report_path, sample):
    if status:
        raise ReportError("分析进程退出异常，请检查依赖、配置或数据源。")
    if "所有相关市场均为非交易日" in output and not sample:
        return False
    if not report_path.is_file() or not db_path.is_file():
        if "解析失败" in output or "invalid JSON" in output:
            raise ReportError("本地模型返回格式不符合要求，未发送报告。")
        if re.search(r"AI 分析 .*失败", output):
            raise ReportError("本地模型调用失败，未发送报告。")
        if "数据获取失败" in output:
            raise ReportError("免费行情接口未返回可用数据，未发送报告。")
        raise ReportError("没有生成可验证的个股报告，未发送。")
    with contextlib.closing(sqlite3.connect(db_path)) as db:
        rows = db.execute("SELECT raw_result FROM analysis_history").fetchall()
    if not rows or not report_path.read_text(encoding="utf-8").strip():
        raise ReportError("缺少分析结果，未发送。")
    brief = os.getenv("LOCAL_CPU_BRIEF") == "true"
    records = []
    for (raw,) in rows:
        try:
            record = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(record, dict) or not (record.get("success") and
                record.get("model_used") and record.get("raw_response")):
            continue
        if brief and (not record.get("code") or not isinstance(record.get("analysis_summary"), str)
                      or not record["analysis_summary"].strip()):
            continue
        records.append(record)
    partial = len(records) != len(rows) or bool(re.search(r"成功: \d+, 失败: [1-9]", output))
    if not records or (partial and not brief):
        raise ReportError("未能确认本地模型生成了有效报告。")
    if brief:
        # Rebuild using only validated rows. Never forward the unfiltered original.
        report = brief_report(records)
        if partial:
            report = "部分标的未通过校验，以下仅展示有效结果。\n\n" + report
        report_path.write_text(report, encoding="utf-8")
    if partial:
        print("::warning::部分标的未能分析，报告只包含成功的标的。")
    return True


def analyze(sample):
    from src.services.stock_list_parser import split_stock_list

    stocks = split_stock_list(os.environ.get("STOCK_LIST", ""))
    if not stocks:
        raise ReportError("请检查 STOCK_LIST Secret。")
    if not re.fullmatch(r"http://127\.0\.0\.1:\d+/v1", os.environ.get("OPENAI_BASE_URL", "")):
        raise ReportError("模型服务必须位于运行器本机。")
    if not os.environ.get("OPENAI_MODEL") or Path(".env").exists():
        raise ReportError("本地模型配置缺失或存在额外配置文件。")
    command = [sys.executable, "-u", "main.py", "--no-notify"]
    if sample:
        os.environ["STOCK_LIST"] = stocks[0]
        command.extend(["--force-run", "--no-market-review"])
    db_path = Path(os.environ["RUNNER_TEMP"]) / "daily.sqlite"
    os.environ["DATABASE_PATH"] = str(db_path)
    if db_path.exists() or any(Path("reports").glob("*.md")):
        raise ReportError("工作区中有旧报告，已停止以避免重复推送。")
    # Only emit fixed stage names; never forward the application's raw output.
    markers = {"===== 开始分析": "开始采集行情", "[LLM调用]": "开始本地推理",
               "[LLM返回]": "收到本地模型输出", "===== 分析完成": "开始生成报告"}
    diagnostic = []
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace") as proc:
        for line in proc.stdout:
            for marker in list(markers):
                if marker in line:
                    print(markers.pop(marker), flush=True)
            if any(token in line for token in ("所有相关市场均为非交易日", "AI 分析 ", "失败:",
                                               "解析失败", "invalid JSON", "数据获取失败")):
                diagnostic.append(line)
    report = next(Path("reports").glob("report_*.md"), Path("reports/missing"))
    if not verify_analysis("\n".join(diagnostic), proc.returncode, db_path, report, sample):
        print("相关市场休市，已跳过。")
        return
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
        print("ready=true", file=outputs)
    print("本地模型已生成个股报告，数据库与报告校验通过。")


def deliver(sample):
    from src.notification_sender.dingtalk_sender import DingtalkSender

    config = SimpleNamespace(dingtalk_webhook_url=os.environ.get("DINGTALK_WEBHOOK_URL"),
                             dingtalk_webhook_keyword=os.environ.get("DINGTALK_WEBHOOK_KEYWORD"),
                             dingtalk_secret=os.environ.get("DINGTALK_SECRET"))
    if not config.dingtalk_webhook_url or not config.dingtalk_secret:
        raise ReportError("缺少钉钉机器人地址或签名密钥。")
    stock, = Path("reports").glob("report_*.md")
    parts = ["自动生成，仅供研究参考，请核对原始行情。"]
    if sample:
        parts.append("首次试运行，仅分析自选列表第一项。定时任务会处理完整列表。")
    parts.append(stock.read_text(encoding="utf-8"))
    if not sample:
        for review in sorted(Path("reports").glob("market_review_*.md")):
            parts.append(review.read_text(encoding="utf-8"))
    title = "股票分析 · 试运行" if sample else "每日股票分析"
    sender = DingtalkSender(config)
    if not sender.send_to_dingtalk("\n\n---\n\n".join(parts), title):
        raise ReportError(f"钉钉未确认完整送达。{sender.last_error}")
    print("钉钉接口已确认接收所有消息分段。")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        stage = {"analyze": analyze, "deliver": deliver}[sys.argv[1]]
        stage(os.environ.get("SAMPLE") == "true")
    except ReportError as exc:
        sys.exit(f"::error::{exc}")
    except Exception as exc:
        # Never echo request URLs, raw responses, reports, or the watchlist.
        sys.exit(f"::error::运行失败 ({type(exc).__name__})，原始内容已隐藏。")
