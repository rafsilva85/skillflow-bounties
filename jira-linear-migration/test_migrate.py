"""Exercise both mappings without connecting to a workspace."""

import json
from itertools import permutations
from pathlib import Path
from unittest import TestCase

from migrate import adf, literal, plan

DATA = Path(__file__).with_name("examples")
TEAM = "11111111-1111-4111-8111-111111111111"
PARENT = "44444444-4444-4444-8444-444444444444"
TO_LINEAR = {"source": "jira", "teamId": TEAM}
TO_JIRA = {"source": "linear", "projectKey": "DOC", "issueTypeId": "10001"}


def fixture(name):
    settings = json.loads((DATA / f"{name}.json").read_text())
    return (DATA / (settings["source"] + ".csv")).read_text(), settings


class MigrationTests(TestCase):
    def test_first_pass(self):
        first = plan(*fixture("linear"))
        (create,) = first["create"]
        self.assertEqual(create["source"], "OPS-8")
        fields = create["body"]["variables"]["input"]
        self.assertEqual(fields["title"], "Release guide, edition 2")
        self.assertIn("\nKeep @people as text.", fields["description"])
        self.assertEqual(fields["priority"], 2)
        self.assertNotIn("parentId", fields)
        self.assertEqual(first["deferred"], [{"source": "OPS-9", "awaiting": "OPS-8"}])
        self.assertEqual(
            first["review"], [{"source": "OPS-10", "reason": "unmapped people"}]
        )
        self.assertEqual(first["ignoredColumns"], ["Components"])

    def test_resume_uses_returned_uuid(self):
        data, cfg = fixture("linear-resume")
        second = plan(data, cfg)
        (item,) = second["create"]
        self.assertEqual(item["body"]["variables"]["input"]["parentId"], PARENT)
        self.assertEqual(second["skip"], [{"source": "OPS-8", "target": PARENT}])
        cfg["completed"]["OPS-9"] = "55555555-5555-4555-8555-555555555555"
        third = plan(data, cfg)
        self.assertEqual(third["create"], [])
        self.assertEqual(len(third["skip"]), 2)
        self.assertEqual(len(third["review"]), 1)

    def test_jira_subtask_does_not_force_status(self):
        data, cfg = fixture("jira")
        output = plan(data, cfg)
        (item,) = output["create"]
        fields = item["body"]["fields"]
        self.assertEqual(fields["parent"], {"key": "DOC-38"})
        self.assertEqual(fields["issuetype"], {"id": "10002"})
        self.assertEqual(fields["assignee"], {"accountId": "acct:example-42"})
        self.assertNotIn("status", fields)
        self.assertEqual(item["check_workflow_after_create"], "Todo")
        cfg.pop("subtaskTypeId")
        self.assertEqual(plan(data, cfg)["review"][0]["source"], "PUB-5")

    def test_multiline_adf(self):
        data, cfg = fixture("jira")
        cfg.pop("completed")
        (root,) = plan(data, cfg)["create"]
        doc = root["body"]["fields"]["description"]
        self.assertEqual(doc["content"][1], {"type": "paragraph", "content": []})
        self.assertEqual(doc["content"][2]["content"][0]["text"], "出版指南")
        self.assertEqual(adf("a\r\nb\rc"), adf("a\nb\nc"))

    def test_markup_is_literal(self):
        text = "~~~\n@team\n#### notes"
        self.assertEqual(literal(text), "~~~~\n" + text + "\n~~~~")
        query = plan("Issue key,Summary\nA-1,example { id }", TO_LINEAR)["create"][0][
            "body"
        ]
        self.assertNotIn("example", query["query"])

    def test_order_and_duplicate_rows(self):
        header = "Issue key,Summary,Parent key\n"
        rows = ["A-1,one,", "A-2,two,A-1", "A-3,three,A-2", "A-4,four,"]
        original = plan(header + "\n".join(rows + [rows[2]]), TO_LINEAR)
        self.assertEqual(original["duplicates"], 1)
        for order in permutations(rows):
            result = plan(header + "\n".join([*order, rows[2]]), TO_LINEAR)
            self.assertEqual(result, original)

    def test_conflicts_stop_the_batch(self):
        for text in (
            "Issue key,Summary\nA-1,a\nA-1,b",
            "Issue key,Summary,summary\nA-1,a,b",
            "Issue key,Summary,Issue ID\nA-1,a,51\nA-2,b,51",
            "Issue key,Summary\nA-1,too,many",
            "Issue key,Summary\ninvalid,a",
            "Issue key,Summary\nA-1,a\0b",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                plan(text, TO_LINEAR)

    def test_parent_mismatch_and_missing_ancestor(self):
        text = "Issue key,Summary,Issue ID,Parent,Parent Key\nA-1,a,12,,\nA-2,b,15,12,A-3\nA-3,c,16,77,\nA-4,d,17,15,"
        out = plan(text, TO_LINEAR)
        self.assertEqual([i["source"] for i in out["review"]], ["A-2", "A-3", "A-4"])
        self.assertEqual(out["deferred"], [])

    def test_cycle_and_descendant(self):
        out = plan(
            "ID,Title,Parent issue\nA-1,a,A-2\nA-2,b,A-3\nA-3,c,A-1\nA-4,d,A-2", TO_JIRA
        )
        self.assertEqual(len(out["review"]), 4)
        self.assertEqual(out["create"] + out["deferred"], [])

    def test_nested_subtask_held(self):
        output = plan(
            "ID,Title,Parent issue\nA-1,a,\nA-2,b,A-1\nA-3,c,A-2",
            {
                **TO_JIRA,
                "subtaskTypeId": "10002",
                "completed": {"A-1": "DOC-1", "A-2": "DOC-2"},
            },
        )
        self.assertEqual(output["create"], [])
        self.assertIn("hierarchy", output["review"][0]["reason"])

    def test_priority_and_workflow_are_explicit(self):
        text = "Issue key,Summary,Priority,Status\nOPS-5,test,Low,Doing"
        for config in [TO_LINEAR, {**TO_LINEAR, "priorities": {"Low": 4}}]:
            self.assertEqual(len(plan(text, config)["review"]), 1)
        config = {**TO_LINEAR, "priorities": {"Low": 4}, "states": {"Doing": PARENT}}
        fields = plan(text, config)["create"][0]["body"]["variables"]["input"]
        self.assertEqual(fields["stateId"], PARENT)
        self.assertEqual(fields["priority"], 4)

    def test_invalid_configuration(self):
        for extra in (
            {"teamId": "not-a-uuid"},
            {"priorities": {"Normal": True}},
            {"priorities": {"Low": 5}},
            {"completed": {"A-1": PARENT, "A-2": PARENT}},
            {"completed": {"A-1": "X-5"}},
            {"projectKey": "DEMO"},
            {"token": "x"},
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                plan("Issue key,Summary\nA-1,title", {**TO_LINEAR, **extra})
        with self.assertRaises(ValueError):
            plan("ID,Title\nA-1,title", {**TO_JIRA, "completed": {"A-1": "OPS-1"}})

    def test_blanks_do_not_drop_owner_or_hide_bad_child(self):
        text = "Issue key,Summary,Assignee ID,Assignee,Parent\nA-1,one,,,\nA-2,two,  ,Team,A-1\nA-3,,,,A-1"
        result = plan(text, TO_LINEAR)
        self.assertEqual(result["deferred"], [])
        self.assertEqual([x["source"] for x in result["review"]], ["A-2", "A-3"])

    def test_key_alone_is_not_a_receipt(self):
        result = plan(
            "ID,Title\nDOC-99,Resume", {**TO_JIRA, "completed": {"EXT-1": "DOC-99"}}
        )
        self.assertEqual(result["skip"], [])
        self.assertNotIn("key", result["create"][0]["body"]["fields"])
