"""Transport and file-boundary tests using synthetic input only."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import server

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"


class ReviewServerTest(unittest.TestCase):
    def test_examples(self):
        a = server.report_for(EXAMPLES / "after.json", EXAMPLES / "before.json")
        self.assertEqual(a["comparison"]["current_minus_baseline"]["resource_changes"], {
            "no_op": -1, "update": -1, "delete_then_create": 1, "forget": 1,
        })
        self.assertEqual(a["current"]["review_indices"]["forget"], [1])
        partial = server.load_summary(EXAMPLES / "partial.json")
        self.assertIn("incomplete", partial["warnings"])
        self.assertEqual(partial["resource_drift"]["delete"], 1)
        self.assertEqual(partial["resource_changes"]["delete"], 0)
        self.assertEqual(partial["deferred_changes"]["create"], 1)
        moved = server.load_summary(EXAMPLES / "move-import.json")
        self.assertEqual(moved["review_indices"]["moved"], [0])
        self.assertEqual(moved["review_indices"]["imported"], [1])

    def test_old_object_cleanup_changes_the_comparison_without_changing_delete_total(self):
        current = EXAMPLES / "deposed.json"
        doc = json.loads(current.read_text())
        del doc["resource_changes"][1]["deposed"]
        doc["resource_changes"][1]["address"] = "terraform_data.other"
        with tempfile.TemporaryDirectory() as tmp:
            baseline = Path(tmp) / "previous.json"
            baseline.write_text(json.dumps(doc))
            report = server.report_for(current, baseline)
        self.assertEqual(report["current"]["review_indices"]["deposed_delete"], [1])
        self.assertEqual(report["comparison"]["current_minus_baseline"], {
            "resource_changes": {"deposed_delete": 1},
        })

    def test_unchanged_counts_and_changed_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "current.json"
            baseline = EXAMPLES / "before.json"
            doc = json.loads(baseline.read_text())
            doc["complete"] = False
            doc["resource_changes"][0]["address"] = "terraform_data.different"
            path.write_text(json.dumps(doc))
            result = server.report_for(path, baseline)
            self.assertEqual(result["comparison"]["current_minus_baseline"], {})
            self.assertTrue(result["comparison"]["baseline_flags"]["complete"])
            self.assertIn("incomplete", result["current"]["warnings"])

    def test_no_invalid_files_or_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "malformed.json"
            for source in (directory, path):
                with self.assertRaises(ValueError):
                    server.load_summary(source)
            for data in (b'\xff', b'{', b'[' * 3000, b'{"format_version":"1.2",'
                         b'"resource_changes":[],"resource_changes":[]}',
                         b'{"format_version":"1.2","resource_changes":[],"junk":NaN}'):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    server.load_summary(path)
            with patch.object(server, "MAX_BYTES", 4), self.assertRaises(ValueError):
                server.load_summary(EXAMPLES / "before.json")

    def test_bad_baseline_exits_without_paths_or_partial_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-name.json"
            path.write_text('{"format_version":"private-value"}')
            p = subprocess.run([sys.executable, str(ROOT / "server.py"), "--print",
                                "--plan", str(EXAMPLES / "before.json"), "--baseline", str(path)],
                               capture_output=True, timeout=10)
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stdout, b"")
            self.assertNotIn(b"private", p.stderr)
            self.assertNotIn(b"Traceback", p.stderr)

    def test_mcp_on_stdio(self):
        asyncio.run(asyncio.wait_for(self.exercise_client(), timeout=25))

    async def exercise_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-filename.json"
            doc = json.loads((EXAMPLES / "after.json").read_text())
            entry = doc["resource_changes"][0]
            entry["address"] = "terraform_data.private-address"
            entry["change"]["before"] = {"value": "private-canary"}
            path.write_text(json.dumps(doc))
            params = StdioServerParameters(command=sys.executable, args=[
                "-B", str(ROOT / "server.py"), "--plan", str(path),
                "--baseline", str(EXAMPLES / "before.json"),
            ])
            with tempfile.TemporaryFile(mode="w+") as errlog:
                async with stdio_client(params, errlog=errlog) as streams:
                    async with ClientSession(*streams) as session:
                        await session.initialize()
                        listing = await session.list_tools()
                        self.assertEqual([tool.name for tool in listing.tools], [server.TOOL])
                        tool = listing.tools[0]
                        self.assertTrue(tool.annotations.readOnlyHint)
                        self.assertFalse(tool.inputSchema["additionalProperties"])
                        self.assertEqual(tool.inputSchema["properties"], {})
                        path.write_text("replaced after startup")
                        result = await session.call_tool(server.TOOL, {})
                        self.assertFalse(result.isError)
                        self.assertNotIn("private-", result.model_dump_json())
                        self.assertEqual(json.loads(result.content[0].text), result.structuredContent)
                        self.assertEqual(result.structuredContent["current"]["review_indices"]
                                         ["delete_then_create"], [0])
                        bad = await session.call_tool(server.TOOL, {"path": "private-other-file"})
                        self.assertTrue(bad.isError)
                        self.assertNotIn("private-", bad.model_dump_json())
                        unknown = await session.call_tool("private-unknown-tool", {})
                        self.assertTrue(unknown.isError)
                        self.assertNotIn("private-", unknown.model_dump_json())
                        again = await session.call_tool(server.TOOL, {})
                        self.assertEqual(again.structuredContent, result.structuredContent)
                errlog.seek(0)
                self.assertNotIn("private-", errlog.read())


if __name__ == "__main__":
    unittest.main()
