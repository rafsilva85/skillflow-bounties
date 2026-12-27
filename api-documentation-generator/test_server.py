"""Exercise the CLI and a real MCP stdio client using only synthetic data."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import server

SCRIPT = Path(__file__).with_name("server.py").resolve()
TOOL = "api_documentation"


def example():
    return {
        "openapi": "3.1.0",
        "info": {"title": "Exports", "version": "1.0"},
        "paths": {
            "/exports": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "resultUrl": {"type": "string", "format": "uri"}
                                    },
                                }
                            }
                        }
                    },
                    "responses": {"202": {"description": "Export queued"}},
                    "callbacks": {
                        "exportReady": {
                            "{$request.body#/resultUrl}": {
                                "post": {
                                    "responses": {"204": {"description": "Notified"}}
                                }
                            }
                        }
                    },
                }
            }
        },
        "webhooks": {
            "exportExpired": {
                "post": {"responses": {"200": {"description": "Acknowledged"}}}
            }
        },
    }


class ServerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "private-canary.json"
        self.path.write_text(json.dumps(example()), encoding="utf-8")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            check=False,
            input=b"",
            capture_output=True,
            timeout=10,
        )

    def check_view(self, view, text):
        self.assertNotIn("private-", text)
        if view in ("all", "paths"):
            self.assertIn("/exports", text)
        markers = {
            "paths": ("202", "application/json"),
            "callbacks": ("204", "exportReady"),
            "webhooks": ("200", "exportExpired"),
        }
        for section, values in markers.items():
            for value in values:
                if view in ("all", section):
                    self.assertIn(value, text)
                else:
                    self.assertNotIn(value, text)

    def test_cli_prints_each_view_without_protocol_messages(self):
        for view in ("all", "paths", "callbacks", "webhooks"):
            with self.subTest(view=view):
                result = self.run_cli(self.path, "--print", view)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, b"")
                self.check_view(view, result.stdout.decode("utf-8"))

    def test_rejects_invalid_file_or_bad_json(self):
        for data in (
            b"\xff",
            b"{",
            b"[]",
            b"[" * 3000,
            b'{"info":{"title":1,"\\u0074itle":2}}',
            b'{"value":NaN}',
            b'{"value":Infinity}',
            b'{"value":1e9999}',
        ):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError) as error:
                server.load_spec(self.path)
            self.assertNotIn("private-", str(error.exception))
        for path in (self.path.parent, self.path.with_name("missing.json")):
            with self.assertRaises(ValueError):
                server.load_spec(path)

    def test_file_size_limit(self):
        size = self.path.stat().st_size
        with patch.object(server, "MAX_BYTES", size):
            self.assertEqual(server.load_spec(self.path), example())
            with self.path.open("ab") as file:
                file.write(b" ")
            with self.assertRaises(ValueError):
                server.load_spec(self.path)

    @unittest.skipUnless(os.name == "posix", "POSIX file types")
    def test_refuses_symlink_and_fifo(self):
        link = self.path.with_name("link.json")
        link.symlink_to(self.path)
        fifo = self.path.with_name("pipe")
        os.mkfifo(fifo)
        for path in (link, fifo):
            with self.assertRaises(ValueError):
                server.load_spec(path)

    def assert_rejected(self, *args):
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertTrue(result.stderr)
        self.assertNotIn(b"private-", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_requires_one_file_and_at_most_one_valid_print_view(self):
        self.assert_rejected()
        self.assert_rejected(self.path, "--print", "private-view")
        self.assert_rejected(self.path, "private-extra")
        self.assert_rejected(self.path, "--print", "paths", "--print", "all")

    def test_startup_errors_do_not_echo_input_or_start_stdio(self):
        for invalid in ('{"openapi":"private-invalid"}', '{"private-partial"'):
            self.path.write_text(invalid, encoding="utf-8")
            self.assert_rejected(self.path)
            self.assert_rejected(self.path, "--print", "all")
        doc = example()
        doc["webhooks"]["exportExpired"] = {"$ref": "file:///private-ref.json"}
        self.path.write_text(json.dumps(doc), encoding="utf-8")
        self.assert_rejected(self.path)
        self.assert_rejected(self.path, "--print", "webhooks")

    def test_mcp_stdio(self):
        asyncio.run(asyncio.wait_for(self.exercise_client(), timeout=25))

    async def exercise_client(self):
        params = StdioServerParameters(
            command=sys.executable, args=["-B", str(SCRIPT), str(self.path)]
        )
        with tempfile.TemporaryFile(mode="w+") as errlog:
            async with (
                stdio_client(params, errlog=errlog) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                listing = await session.list_tools()
                self.assertEqual([tool.name for tool in listing.tools], [TOOL])
                tool = listing.tools[0]
                self.assertTrue(tool.annotations.readOnlyHint)
                self.assertFalse(tool.annotations.openWorldHint)
                self.assertFalse(tool.inputSchema["additionalProperties"])
                self.assertEqual(set(tool.inputSchema["properties"]), {"view"})
                self.assertEqual(
                    tool.inputSchema["properties"]["view"]["default"], "all"
                )
                self.path.write_text("private-replacement", encoding="utf-8")
                default = await session.call_tool(TOOL, {})
                self.assertFalse(default.isError)
                for view in ("all", "paths", "callbacks", "webhooks"):
                    result = await session.call_tool(TOOL, {"view": view})
                    self.assertFalse(result.isError)
                    self.assertEqual(len(result.content), 1)
                    self.check_view(view, result.content[0].text)
                    if view == "all":
                        self.assertEqual(result.content, default.content)
                for name, args in (
                    (TOOL, {"path": str(self.path), "view": "all"}),
                    (TOOL, {"url": "https://private-host.invalid"}),
                    (TOOL, {"view": "private-view"}),
                    (TOOL, {"view": ["private-view"]}),
                    (TOOL, {"view": None}),
                    ("private-tool", {}),
                ):
                    result = await session.call_tool(name, args)
                    self.assertTrue(result.isError)
                    self.assertNotIn("private-", result.model_dump_json())
                again = await session.call_tool(TOOL, {})
                self.assertEqual(again.content, default.content)
            errlog.seek(0)
            self.assertNotIn("private-", errlog.read())


if __name__ == "__main__":
    unittest.main()
