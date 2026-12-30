import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from review import InvalidPlan, load, page, review

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE / "examples"


def fixture(name="replacement"):
    return json.loads((EXAMPLES / (name + ".json")).read_text(encoding="utf-8"))


class ReviewTests(unittest.TestCase):
    def test_current_row_wins_in_either_order(self):
        data = fixture()
        changes = data["resource_changes"]
        for expected in (2, 0):
            result = review(data)
            self.assertEqual(result["findings"], [{
                "check": 0, "instance": 1, "aggregate": "fail", "status": "fail",
                "deposed_rows": 1, "match": "current", "change_row": expected,
                "action": "destroy_then_create", "replace_path_count": 1,
                "reason": "cannot_update",
            }])
            self.assertEqual(result["instances"]["pass"], 1)
            self.assertEqual(result["objects"]["fail"], 1)
            self.assertTrue(result["flags"]["errored"])
            changes.reverse()

    def test_deposed_is_not_a_current_action(self):
        data = fixture()
        data["resource_changes"].pop()
        item, = review(data)["findings"]
        self.assertEqual(item["match"], "no_current_row")
        self.assertEqual(item["deposed_rows"], 1)
        self.assertNotIn("action", item)

    def test_duplicate_current_rows_are_ambiguous(self):
        data = fixture()
        data["resource_changes"].append(data["resource_changes"][-1])
        item, = review(data)["findings"]
        self.assertEqual(item["match"], "ambiguous")
        self.assertNotIn("change_row", item)

    def test_unknown_is_not_a_failure(self):
        report = load(EXAMPLES / "pending.json")
        self.assertEqual(report["instances"]["unknown"], 1)
        self.assertEqual(report["instances"]["fail"], 0)
        self.assertEqual(report["findings"][0]["action"], "create")

    def test_no_instance_does_not_erase_group_error(self):
        report = load(EXAMPLES / "blocked.json")
        item, = report["findings"]
        self.assertIsNone(item["instance"])
        self.assertEqual(item["status"], "error")
        self.assertEqual(sum(report["instances"].values()), 0)

    def test_same_string_on_nonresource_is_not_a_match(self):
        data = fixture("pending")
        data["checks"][0]["address"]["kind"] = "output_value"
        item, = review(data)["findings"]
        self.assertEqual(item["match"], "not_resource")
        self.assertNotIn("action", item)

    def test_distinguish_absent_empty_and_passing(self):
        plan = {"format_version": "1.0", "planned_values": {}}
        self.assertFalse(review(plan)["checks_present"])
        plan["checks"] = []
        self.assertTrue(review(plan)["checks_present"])
        plan["checks"].append({"status": "pass"})
        self.assertEqual(review(plan)["objects"]["pass"], 1)
        self.assertEqual(review(plan)["findings"], [])
        self.assertIsNone(review(plan)["flags"]["applyable"])

    def test_single_failure_out_of_a_hundred(self):
        data = fixture("pending")
        group = data["checks"][0]
        group["status"] = "fail"
        group["instances"] = [{"status": "pass"} for _ in range(100)]
        group["instances"][76] = {"status": "fail"}
        report = review(data)
        item, = report["findings"]
        self.assertEqual(item["instance"], 76)
        self.assertEqual(item["match"], "missing_address")
        self.assertEqual(report["instances"]["pass"], 99)

    def test_paging_keeps_original_indices(self):
        data = fixture("pending")
        data["checks"][0]["instances"] *= 41
        result = review(data)
        self.assertEqual(page(result, 1)["pages"], 3)
        self.assertEqual(page(result, 3)["findings"][0]["instance"], 40)
        self.assertIn("error", page(result, 4))
        self.assertIn("error", page(result, 0))

    def test_unknown_fields_and_messages_are_not_forwarded(self):
        data = fixture()
        current = data["resource_changes"][-1]
        instance = data["checks"][0]["instances"][1]
        current["address"] = instance["address"]["to_display"] = "PRIVATE_FIXTURE"
        current["action_reason"] = instance["status"] = "PRIVATE_FIXTURE"
        current["change"]["replace_paths"] = [["PRIVATE_FIXTURE"]]
        report = review(data)
        self.assertEqual(report["instances"]["unrecognized"], 1)
        self.assertNotIn("PRIVATE_FIXTURE", json.dumps(report))
        current["change"]["actions"] = ["PRIVATE_FIXTURE"]
        result = review(data)
        self.assertNotIn("PRIVATE_FIXTURE", json.dumps(result))
        self.assertEqual(result["findings"][0]["action"], "unrecognized")

    def test_replacement_order_and_retention(self):
        data = fixture()
        change = data["resource_changes"][-1]["change"]
        for actions, expected in [(["create", "delete"], "create_then_destroy"),
                                  (["create", "forget"], "create_then_forget")]:
            change["actions"] = actions
            self.assertEqual(review(data)["findings"][0]["action"], expected)

    def test_reject_invalid_rows_state_and_major_versions(self):
        for delta in ({"format_version": "2.0"}, {"checks": {}}, {"complete": 1},
                      {"resource_changes": [{"address": "a", "change": {"actions": []}}]},
                      {"checks": [{"status": "fail", "instances": [1]}]}):
            with self.subTest(delta=delta), self.assertRaises(InvalidPlan):
                review({**fixture(), **delta})
        with self.assertRaises(InvalidPlan):
            review({"format_version": "1.0", "values": {}, "checks": []})

    def test_invalid_file_leaves_no_path_or_input_in_cli_errors(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "PRIVATE_FIXTURE.json"
            for invalid in ['{"planned_values":NaN,"format_version":"1.2"}',
                            '{"format_version":"1.0","planned_values":{},"planned_values":{}}',
                            '{"PRIVATE_FIXTURE":']:
                path.write_text(invalid, encoding="utf-8")
                result = subprocess.run([sys.executable, str(HERE / "review.py"), str(path),
                                         "--print"], capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn(b"PRIVATE_FIXTURE", result.stderr + result.stdout)

    def test_mcp_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def check():
            params = StdioServerParameters(command=sys.executable, args=[
                str(HERE / "review.py"), str(EXAMPLES / "replacement.json")])
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tool, = (await session.list_tools()).tools
                    self.assertEqual(tool.name, "review_plan_checks")
                    self.assertEqual(list(tool.inputSchema["properties"]), ["page_number"])
                    result = await session.call_tool(tool.name, {})
                    self.assertFalse(result.isError)
                    self.assertNotIn("PRIVATE_FIXTURE", result.model_dump_json())
                    self.assertEqual(result.structuredContent, page(review(fixture()), 1))

        asyncio.run(asyncio.wait_for(check(), timeout=20))


if __name__ == "__main__":
    unittest.main()
