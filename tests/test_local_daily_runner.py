"""Check the public-workflow guardrails without live services or repository secrets."""

import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import yaml


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("local_daily", ROOT / ".github/scripts/local_daily.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class DailyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "daily.db"
        self.report = Path(folder.name) / "report.md"

    def write(self, valid=True):
        self.report.write_text("local report", encoding="utf-8")
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE analysis_history(raw_result TEXT)")
        record = {"success": valid, "model_used": "local", "raw_response": "generated"}
        db.execute("INSERT INTO analysis_history VALUES (?)", (json.dumps(record),))
        db.commit()

    def verify(self, text="", status=0, sample=False):
        return runner.verify_analysis(text, status, self.db, self.report, sample)

    def test_only_verified_reports(self):
        with self.assertRaises(runner.ReportError):
            self.verify()
        self.write()
        self.assertTrue(self.verify())
        with self.assertRaises(runner.ReportError):
            self.verify(status=1)

    def test_failed_inference_rejected(self):
        self.write(False)
        with self.assertRaises(runner.ReportError):
            self.verify()

    @patch.dict("os.environ", {"LOCAL_CPU_BRIEF": "true"})
    def test_partial_delivery_is_rebuilt_exclusively_from_valid_rows(self):
        self.write(False)
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        row = {"code": "TEST", "success": True, "model_used": "local",
               "raw_response": "generated", "analysis_summary": "样例摘要"}
        for raw in ("invalid json", json.dumps(row), json.dumps(dict(row, code="EXCLUDED", analysis_summary=""))):
            db.execute("INSERT INTO analysis_history VALUES (?)", (raw,))
        db.commit()
        self.assertTrue(self.verify())
        text = self.report.read_text(encoding="utf-8")
        self.assertIn("仅展示有效结果", text)
        self.assertIn("样例摘要", text)
        self.assertNotIn("local report", text)
        self.assertNotIn("EXCLUDED", text)
        self.assertNotIn("generated", text)

    def test_brief_is_a_summary_not_a_default_trade_signal(self):
        report = runner.brief_report([dict(code="TEST", analysis_summary="样例摘要",
                                           operation_advice="fallback", technical_analysis="量价",
                                           risk_warning="风险说明")])
        self.assertIn("样例摘要", report)
        self.assertIn("量价", report)
        self.assertIn("风险说明", report)
        self.assertNotIn("fallback", report)
        with self.assertRaises(runner.ReportError):
            runner.brief_report([{"code": "TEST"}])

    def test_brief_prompt_only_uses_market_fields(self):
        from src.core.local_daily_prompt import snapshot

        text = snapshot({"today": {"close": 15.8, "other": "private"}, "news": "private",
                         "trend_analysis": {"ma_alignment": "排列"}, "realtime": None})
        self.assertIn("15.8", text)
        self.assertIn("排列", text)
        self.assertNotIn("private", text)

    def test_trading_day_and_sample(self):
        message = "今日所有相关市场均为非交易日，跳过执行。"
        self.assertFalse(self.verify(message))
        with self.assertRaises(runner.ReportError):
            self.verify(message, sample=True)

    def test_public_workflow_secret_separation(self):
        source = (ROOT / ".github/workflows/01-daily-local.yml").read_text(encoding="utf-8")
        workflow = yaml.safe_load(source)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertNotIn("upload-artifact", source)
        self.assertNotIn("GEMINI_API_KEY", source)
        steps = workflow["jobs"]["report"]["steps"]
        analyze = next(step for step in steps if step.get("id") == "analyze")
        self.assertNotIn("DINGTALK", str(analyze))
        delivery = next(step for step in steps if step.get("run", "").endswith(" deliver"))
        self.assertIn("outputs.ready", delivery["if"])
        self.assertIn("DINGTALK_WEBHOOK_KEYWORD", delivery["env"])
        self.assertNotIn("STOCK_LIST", str(delivery))


if __name__ == "__main__":
    unittest.main()
