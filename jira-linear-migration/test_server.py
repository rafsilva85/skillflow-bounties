"""Exercise both migration directions through the CLI and an MCP stdio client."""

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().with_name("server.py")
TOOL = "migration_plan"
TEAM = "11111111-1111-4111-8111-111111111111"
CASES = (
    ({"source": "jira", "teamId": TEAM}, "Issue key,Summary,Description", "OPS"),
    (
        {"source": "linear", "projectKey": "DEMO", "issueTypeId": "10001"},
        "ID,Title,Description",
        "ENG",
    ),
)


class ServerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.csv = Path(directory.name) / "private-issues.csv"
        self.config = Path(directory.name) / "private-config.json"
        self.args = [str(self.csv), str(self.config)]

    def prepare(self, config, header, key):
        self.config.write_text(json.dumps(config), encoding="utf-8")
        self.csv.write_text(
            f'{header}\n{key}-1,"Fix, 登录","private-note\nsecond line"\n'
            f"{key}-2,,Missing title\n",
            encoding="utf-8-sig",
            newline="",
        )

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SERVER), *args],
            input=b"",
            capture_output=True,
            timeout=12,
            check=False,
        )

    def assert_rejected(self, *args):
        result = self.cli(*args)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertTrue(result.stderr)
        self.assertNotIn(b"private-", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_cli_both_directions_and_empty_title(self):
        for config, header, key in CASES:
            with self.subTest(source=config["source"]):
                self.prepare(config, header, key)
                result = self.cli(*self.args, "--print")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, b"")
                plan = json.loads(result.stdout)
                self.assertEqual(plan["skip"], [])
                self.assertEqual([r["source"] for r in plan["review"]], [f"{key}-2"])
                (item,) = plan["create"]
                self.assertEqual(item["source"], f"{key}-1")
                if config["source"] == "jira":
                    fields = item["body"]["variables"]["input"]
                    self.assertEqual(fields["teamId"], TEAM)
                    self.assertEqual(fields["title"], "Fix, 登录")
                    self.assertIn("private-note\nsecond line", fields["description"])
                else:
                    fields = item["body"]["fields"]
                    self.assertEqual(fields["project"]["key"], "DEMO")
                    self.assertEqual(fields["issuetype"]["id"], "10001")
                    self.assertEqual(fields["summary"], "Fix, 登录")
                    paragraphs = fields["description"]["content"]
                    self.assertEqual(
                        [p["content"][0]["text"] for p in paragraphs],
                        ["private-note", "second line"],
                    )
                for path in (self.csv, self.config):
                    self.assertNotIn(path.name, str(plan))

    def test_bad_inputs_fail_before_print_or_stdio(self):
        for target, content in (
            (self.csv, b"private-data\xff"),
            (self.config, b'{"private-setting":'),
            (self.config, b'{"source":"private-source"}'),
            (
                self.config,
                f'{{"source":"private-source","source":"jira","teamId":"{TEAM}"}}'.encode(),
            ),
            (self.csv, None),
            (self.config, None),
        ):
            self.prepare(*CASES[0])
            if content is None:
                target.unlink()
            else:
                target.write_bytes(content)
            for options in ((), ("--print",)):
                with self.subTest(target=target.name, content=content, options=options):
                    self.assert_rejected(*self.args, *options)

    def test_bounded_input_and_plan(self):
        self.prepare(*CASES[0])
        # Valid JSON with enough leading whitespace to exceed the file limit.
        config = self.config.read_text(encoding="utf-8")
        self.config.write_text(" " * (2 * 1024 * 1024) + config, encoding="utf-8")
        self.assert_rejected(*self.args, "--print")

        # Each row fits. Together they exceed the plan limit in UTF-8 bytes.
        self.config.write_text(config, encoding="utf-8")
        lines = [f"OPS-{i},Fix,private-note" + "字" * 15000 for i in range(1, 7)]
        self.csv.write_text("\n".join([CASES[0][1], *lines]), encoding="utf-8")
        self.assert_rejected(*self.args)
        self.assert_rejected(*self.args, "--print")

    def test_cli_rejects_extra_arguments(self):
        self.prepare(*CASES[0])
        self.assert_rejected(self.csv, "--print")
        self.assert_rejected(
            *self.args, "--print", self.csv.with_name("private-output.json")
        )
        self.assert_rejected(*self.args, "--private-flag")
        self.assert_rejected(*self.args, "--pri")

    def test_stdio_is_a_fixed_plan_without_path_arguments(self):
        for case in CASES:
            with self.subTest(source=case[0]["source"]):
                self.prepare(*case)
                result = self.cli(*self.args, "--print")
                self.assertEqual(result.returncode, 0, result.stderr)
                asyncio.run(
                    asyncio.wait_for(self.exercise(json.loads(result.stdout)), 30)
                )

    async def exercise(self, expected):
        params = StdioServerParameters(
            command=sys.executable, args=["-B", str(SERVER), *self.args]
        )
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as log:
            async with (
                stdio_client(params, errlog=log) as streams,
                ClientSession(*streams) as client,
            ):
                await client.initialize()
                tools = (await client.list_tools()).tools
                self.assertEqual([tool.name for tool in tools], [TOOL])
                self.assertTrue(tools[0].annotations.readOnlyHint)
                self.assertFalse(tools[0].annotations.openWorldHint)
                schema = tools[0].inputSchema
                self.assertEqual(schema["type"], "object")
                self.assertEqual(schema.get("properties", {}), {})
                self.assertFalse(schema["additionalProperties"])

                # Replace both inputs before the first call.
                self.csv.write_text("private-replacement", encoding="utf-8")
                self.config.write_text("{}", encoding="utf-8")
                await self.assert_plan(client, expected)
                for name, args in (
                    (TOOL, {"path": str(self.csv)}),
                    (TOOL, {"csv": str(self.csv), "config": str(self.config)}),
                    (TOOL, {"private-option": True}),
                    ("private-unknown", {}),
                ):
                    reply = await client.call_tool(name, args)
                    self.assertTrue(reply.isError)
                    self.assertNotIn("private-", reply.model_dump_json())

                self.csv.unlink()
                self.config.unlink()
                await self.assert_plan(client, expected)
            log.seek(0)
            self.assertNotIn("private-", log.read())

    async def assert_plan(self, client, expected):
        reply = await client.call_tool(TOOL, {})
        self.assertFalse(reply.isError)
        (part,) = reply.content
        self.assertEqual(part.type, "text")
        self.assertEqual(json.loads(part.text), expected)


if __name__ == "__main__":
    unittest.main()
