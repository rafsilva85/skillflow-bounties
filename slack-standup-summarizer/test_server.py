"""Black-box CLI and MCP checks using a synthetic Slack channel export."""

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SCRIPT = Path(__file__).resolve().with_name("server.py")
TOOL = "slack_standup"
ZONE = "America/New_York"
DAY = "2024-11-03"
ROOT = "1730606400.000000"
OTHER = "1730606400.000001"
BUCKETS = ("done", "next", "blocked", "no_blockers", "review")


def message(ts, user, text, thread=None):
    row = {"type": "message", "ts": ts, "user": user, "text": text}
    if thread:
        row["thread_ts"] = thread
    return row


def channel():
    # New York had two local 01:30s and a 25-hour day on November 3.
    return [
        message("1730606399.999999", "U3", "Done: previous day"),
        message(ROOT, "U3", "Done: open standup", ROOT),
        message(OTHER, "U4", "Done: open planning", OTHER),
        message("1730611800.000001", "U1", "Done: ship", ROOT),
        message("1730615400.000002", "U1", "Next: verify", ROOT),
        message("1730615400.000003", "U4", "Next: plan", OTHER),
        message("1730696399.999999", "U2", "Blocked: awaiting review", ROOT),
        message("1730696400.000000", "U1", "Done: next day", ROOT),
    ]


class ServerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "private-channel.json"
        self.path.write_text(json.dumps(channel()), encoding="utf-8")
        self.args = [str(self.path), "--timezone", ZONE]

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            input=b"",
            capture_output=True,
            timeout=12,
            check=False,
        )

    def summary(self, day, *options):
        result = self.cli(*self.args, *options, "--print", day)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout)
        self.assertEqual(report["day"], day)
        self.assertEqual(report["timezone"], ZONE)
        return report

    def check_entries(self, report, expected):
        people = report["people"]
        self.assertIsInstance(people, list)
        self.assertCountEqual(
            [p["user"] for p in people], {user for user, *_ in expected}
        )
        actual = []
        for person in people:
            for bucket in BUCKETS:
                self.assertIsInstance(person[bucket], list)
                for item in person[bucket]:
                    actual.append((person["user"], bucket, item["ts"], item["text"]))
        self.assertCountEqual(actual, expected)
        self.assertEqual(
            report["counts"],
            {
                key: sum(bucket == key for _, bucket, _, _ in expected)
                for key in BUCKETS
            },
        )

    def test_cli_includes_both_sides_of_dst_fold_and_excludes_adjacent_days(self):
        report = self.summary(DAY)
        self.assertIsNone(report["thread_ts"])
        self.check_entries(
            report,
            [
                ("U3", "done", ROOT, "open standup"),
                ("U4", "done", OTHER, "open planning"),
                ("U1", "done", "1730611800.000001", "ship"),
                ("U1", "next", "1730615400.000002", "verify"),
                ("U4", "next", "1730615400.000003", "plan"),
                ("U2", "blocked", "1730696399.999999", "awaiting review"),
            ],
        )
        user = next(p for p in report["people"] if p["user"] == "U1")
        self.assertEqual(user["done"][0]["local"], "2024-11-03T01:30:00.000001-04:00")
        self.assertEqual(user["next"][0]["local"], "2024-11-03T01:30:00.000002-05:00")
        self.check_entries(
            self.summary("2024-11-02"),
            [
                ("U3", "done", "1730606399.999999", "previous day"),
            ],
        )
        self.check_entries(self.summary("2024-11-05"), [])

    def test_cli_thread_only_includes_replies_for_the_selected_day(self):
        report = self.summary(DAY, "--thread", ROOT)
        self.assertEqual(report["thread_ts"], ROOT)
        self.check_entries(
            report,
            [
                ("U1", "done", "1730611800.000001", "ship"),
                ("U1", "next", "1730615400.000002", "verify"),
                ("U2", "blocked", "1730696399.999999", "awaiting review"),
            ],
        )
        self.check_entries(
            self.summary("2024-11-04", "--thread", ROOT),
            [
                ("U1", "done", "1730696400.000000", "next day"),
            ],
        )
        self.check_entries(
            self.summary(DAY, "--thread", OTHER),
            [
                ("U4", "next", "1730615400.000003", "plan"),
            ],
        )

    def test_cli_resolves_history_before_filtering_by_day_and_thread(self):
        original = "1730611800.000001"
        deleted = "1730615400.000002"
        events = [
            {
                "type": "message",
                "subtype": "message_changed",
                "ts": "1730696400.000001",
                "message": message(
                    original, "U1", "已完成：修复\n阻塞：无\ncheck logs"
                ),
            },
            {
                "type": "message",
                "subtype": "message_deleted",
                "ts": "1730696400.000002",
                "deleted_ts": deleted,
            },
            message(original, "U1", "Done: private-original", ROOT),
            message(deleted, "U2", "Next: private-deleted", ROOT),
        ]
        self.path.write_text(json.dumps(events), encoding="utf-8")
        report = self.summary(DAY, "--thread", ROOT)
        self.assertNotIn("private-", json.dumps(report))
        self.check_entries(
            report,
            [
                ("U1", "done", original, "修复"),
                ("U1", "no_blockers", original, "无"),
                ("U1", "review", original, "check logs"),
            ],
        )
        note = report["people"][0]["review"][0]
        self.assertTrue(note["edited"])
        self.assertEqual(note["thread_ts"], ROOT)
        self.assertEqual(note["line"], 3)
        self.check_entries(self.summary("2024-11-04"), [])

    def assert_rejected(self, *args):
        result = self.cli(*args)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")
        self.assertTrue(result.stderr)
        self.assertNotIn(b"private-", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_bad_arguments_keep_values_out_of_diagnostics(self):
        self.assert_rejected()
        self.assert_rejected(self.path, "--timezone", "private-zone", "--print", DAY)
        self.assert_rejected(*self.args, "--thread", "private-thread", "--print", DAY)
        self.assert_rejected(*self.args, "--private-option")
        for day in ("private-day", "2024-02-30", "2024-1-03", "20241103"):
            with self.subTest(day=day):
                self.assert_rejected(*self.args, "--print", day)

    def test_broken_export_fails_before_stdio_or_print(self):
        for data in (
            b'{"private-key":true}',
            b'["private-truncated"',
            b"private-utf8\xff",
            b'[{"private-key":1,"private-key":2}]',
            b'[{"private-key":1e999}]',
        ):
            self.path.write_bytes(data)
            for options in ((), ("--print", DAY)):
                with self.subTest(data=data, options=options):
                    self.assert_rejected(*self.args, *options)
        self.assert_rejected(
            self.path.with_name("private-missing.json"), "--timezone", ZONE
        )

    def test_stdio_matches_cli_and_keeps_one_snapshot(self):
        asyncio.run(asyncio.wait_for(self.exercise_client(), timeout=35))

    async def exercise_client(self):
        opts = ["--thread", ROOT]
        # Each row is valid. Together the third day exceeds 256 KiB in UTF-8.
        large = [
            message(f"1730782800.00000{i}", "U1", "Done: private-" + "字" * 31000, ROOT)
            for i in range(3)
        ]
        self.path.write_text(json.dumps(channel() + large), encoding="utf-8")
        self.assert_rejected(*self.args, *opts, "--print", "2024-11-05")
        snapshots = {day: self.summary(day, *opts) for day in (DAY, "2024-11-04")}
        params = StdioServerParameters(
            command=sys.executable, args=["-B", str(SCRIPT), *self.args, *opts]
        )
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errlog:
            async with (
                stdio_client(params, errlog=errlog) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual([t.name for t in tools], [TOOL])
                schema = tools[0].inputSchema
                self.assertEqual(set(schema["properties"]), {"day"})
                self.assertEqual(schema["required"], ["day"])
                self.assertFalse(schema["additionalProperties"])

                # Replace the export before the first call, including a day yet to be read.
                self.path.write_text("[]", encoding="utf-8")
                for day, expected in snapshots.items():
                    reply = await session.call_tool(TOOL, {"day": day})
                    self.assertFalse(reply.isError)
                    self.assertEqual(len(reply.content), 1)
                    self.assertEqual(reply.content[0].type, "text")
                    self.assertEqual(json.loads(reply.content[0].text), expected)

                for name, args in (
                    (TOOL, {}),
                    (TOOL, {"day": None}),
                    (TOOL, {"day": ["private-day"]}),
                    (TOOL, {"day": "private-day"}),
                    (TOOL, {"day": "2024-02-30"}),
                    (TOOL, {"day": "20241103"}),
                    (TOOL, {"day": "2024-11-05"}),
                    (TOOL, {"day": DAY, "path": str(self.path)}),
                    (TOOL, {"day": DAY, "thread": "private-thread"}),
                    (TOOL, {"day": DAY, "timezone": "private-zone"}),
                    ("private-tool", {"day": DAY}),
                ):
                    with self.subTest(name=name, args=args):
                        reply = await session.call_tool(name, args)
                        self.assertTrue(reply.isError)
                        self.assertNotIn("private-", reply.model_dump_json())

                self.path.unlink()
                again = await session.call_tool(TOOL, {"day": DAY})
                self.assertFalse(again.isError)
                self.assertEqual(json.loads(again.content[0].text), snapshots[DAY])
            errlog.seek(0)
            self.assertNotIn("private-", errlog.read())


if __name__ == "__main__":
    unittest.main()
