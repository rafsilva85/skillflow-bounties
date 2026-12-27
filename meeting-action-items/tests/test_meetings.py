import unittest

from meeting import reconcile


def transcript(*rows):
    """One event per line, with the whole line as the default quotation."""
    lines, events = [], []
    for number, (text, event_id, kind, fields) in enumerate(rows, 1):
        lines.append(text)
        events.append(dict(id=event_id, line=number, kind=kind, quote=text) | fields)
    return {"lines": lines, "events": events}


ASSIGN = ("Ann will draft the map by Friday.", "a", "create",
          dict(owner="Ann", task="draft the map", due="Friday"))


class MeetingTests(unittest.TestCase):
    def test_amendments_preserve_field_sources(self):
        result = reconcile(transcript(
            ASSIGN,
            ("Lee takes over.", "b", "amend", dict(prior="a", owner="Lee")),
            ("Move it to Monday.", "c", "amend", dict(prior="b", due="Monday")),
        ))
        item, = result["open"]
        self.assertEqual((item["root"], item["current"]), ("a", "c"))
        self.assertEqual(item["history"], ["a", "b", "c"])
        self.assertEqual(item["owner"], {"value": "Lee", "line": 2})
        self.assertEqual(item["task"], {"value": "draft the map", "line": 1})
        self.assertEqual(item["due"], {"value": "Monday", "line": 3})
        self.assertEqual(result["review"], [])

    def test_chinese_handoff_and_completion(self):
        result = reconcile(transcript(
            ("小周负责整理清单。", "a", "create", dict(owner="小周", task="整理清单")),
            ("改由小王负责。", "b", "amend", dict(prior="a", owner="小王")),
            ("清单已经整理好了。", "c", "done", dict(prior="b")),
        ))
        self.assertEqual(result["open"], [])
        item, = result["closed"]
        self.assertEqual(item["resolution"], "done")
        self.assertEqual(item["history"], ["a", "b", "c"])
        self.assertEqual(item["owner"], {"value": "小王", "line": 2})
        self.assertEqual(item["task"], {"value": "整理清单", "line": 1})
        self.assertEqual(result["review"], [])

    def test_invalid_references_never_change_history(self):
        result = reconcile(transcript(
            ("Cancel that.", "before", "cancel", dict(prior="a")),
            ASSIGN,
            ("Move to Monday.", "b", "amend", dict(prior="a", due="Monday")),
            ("Finished.", "stale", "done", dict(prior="a")),
            ("Cancel it.", "c", "cancel", dict(prior="b")),
            ("Now Tuesday.", "late", "amend", dict(prior="c", due="Tuesday")),
            ("Finished.", "unknown", "done", dict(prior="missing")),
        ))
        self.assertEqual(result["open"], [])
        item, = result["closed"]
        self.assertEqual(item["resolution"], "cancel")
        self.assertEqual(item["history"], ["a", "b", "c"])
        self.assertEqual(item["due"]["value"], "Monday")
        self.assertEqual([r["id"] for r in result["review"]],
                         ["before", "stale", "late", "unknown"])

    def test_missing_or_unsupported_claims_require_review(self):
        for fields in (
            dict(task="draft"),
            dict(owner="Anna"),
            dict(owner="Ann", task="draft"),
            dict(owner="Anna", task="draft", due="Monday"),
            dict(owner="Anna", task="draft", quote="Anna will draft it."),
            dict(owner="Anna", task="draft", quote="will draft"),
        ):
            with self.subTest(fields=fields):
                result = reconcile(transcript(("Anna will draft.", "a", "create", fields)))
                self.assertEqual(result["open"], [])
                issue, = result["review"]
                self.assertEqual((issue["id"], issue["line"]), ("a", 1))
                self.assertTrue(issue["reason"])

    def test_suggestion_does_not_assign_work(self):
        result = reconcile(transcript(
            ("建议小林核对预算。", "s", "suggest", dict(owner="小林", task="核对预算")),
        ))
        self.assertEqual(result["open"], [])
        self.assertEqual([r["id"] for r in result["review"]], ["s"])

    def test_id_must_start_with_a_letter(self):
        data = transcript(ASSIGN)
        data["events"][0]["id"] = "1a"
        with self.assertRaises(ValueError):
            reconcile(data)

    def test_events_must_follow_line_order(self):
        data = transcript(ASSIGN, ("Done.", "b", "done", dict(prior="a")))
        data["events"].reverse()
        with self.assertRaises(ValueError):
            reconcile(data)

    def test_replay_and_id_collision(self):
        data = transcript(ASSIGN)
        first, = data["events"]
        data["events"].append(first.copy())
        result = reconcile(data)
        item, = result["open"]
        self.assertEqual(item["history"], ["a"])
        self.assertEqual(result["evidence"], [
            dict(id="a", line=1, kind="create", quote=ASSIGN[0]),
        ])
        self.assertEqual(result["review"], [])
        data["events"][-1]["task"] = "draft"
        with self.assertRaises(ValueError):
            reconcile(data)
