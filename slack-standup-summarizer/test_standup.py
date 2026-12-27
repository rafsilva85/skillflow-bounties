"""Synthetic exports and event records. Run with the Python standard library."""

import json
from itertools import permutations
from pathlib import Path
from unittest import TestCase

from server import load_export
from standup import build, lines, report, ticks

DAY = "2024-11-03"
ZONE = "America/New_York"
PARENT = "1730606399.999999"
A = "1730611800.000001"
B = "1730615400.000002"
LATER = "1730710000.000012"
EXAMPLES = Path(__file__).with_name("examples")


def row(ts=A, text="Done: typed", **more):
    return {"type": "message", "ts": ts, "user": "U17", "text": text, **more}


def daily(data, thread=None, day=DAY):
    return report(build(data, ZONE, thread), day, ZONE, thread)


class ExportTests(TestCase):
    def test_overnight(self):
        data = load_export(EXAMPLES / "overnight.json")
        summary = daily(data, PARENT)
        self.assertEqual(
            summary["counts"],
            {"done": 3, "next": 2, "blocked": 1, "no_blockers": 1, "review": 0},
        )
        a, b = summary["people"]
        self.assertEqual(a["done"][0]["line"], 2)
        self.assertEqual(a["done"][1]["ts"], A)
        self.assertEqual(a["done"][1]["local"], "2024-11-03T01:30:00.000001-04:00")
        self.assertEqual(b["next"][0]["local"], "2024-11-03T01:30:00.000002-05:00")
        self.assertEqual(b["no_blockers"][0]["text"], "none")
        self.assertEqual(daily(data, PARENT, "2024-11-02")["people"], [])

    def test_corrections_are_order_independent(self):
        data = load_export(EXAMPLES / "corrections.json")
        expected = daily(data)
        for order in permutations(data):
            self.assertEqual(daily(list(order)), expected)
        (person,) = expected["people"]
        (entry,) = person["done"]
        self.assertTrue(entry["edited"])
        self.assertEqual((entry["ts"], entry["text"]), (A, "rollback verified"))
        self.assertEqual(person["blocked"], [])
        self.assertNotIn("old ticket", json.dumps(expected))
        self.assertEqual(daily(data, day="2024-11-04")["people"], [])

    def test_handoff(self):
        data = load_export(EXAMPLES / "handoff.json")
        a, b = daily(data)["people"]
        self.assertEqual(a["done"][0]["text"], "合并翻译")
        self.assertEqual(a["no_blockers"][0]["text"], "无")
        self.assertEqual(
            [m["text"] for m in b["next"]], ["review release notes", "check navigation"]
        )
        self.assertEqual(b["review"][0]["line"], 2)
        self.assertEqual(b["blocked"][0]["line"], 3)

    def test_nested_edit_and_thread_inheritance(self):
        original = row(thread_ts=PARENT)
        change = {
            "type": "message",
            "subtype": "message_changed",
            "hidden": True,
            "ts": LATER,
            "message": row(text="Next: deploy", edited={"ts": B}),
            "previous_message": row(text="Blocked: obsolete"),
        }
        (user,) = daily([change, original], PARENT)["people"]
        self.assertEqual(user["next"][0]["ts"], A)
        self.assertEqual(user["done"] + user["blocked"], [])
        deleted = {
            "type": "message",
            "subtype": "message_deleted",
            "deleted_ts": A,
            "ts": LATER,
        }
        self.assertEqual(daily([change, deleted, original], PARENT)["people"], [])

    def test_latest_snapshot_wins(self):
        data = [
            row(edited={"ts": LATER}, text="Done: closed"),
            row(),
            row(edited={"ts": B}, text="Next: redo"),
        ]
        self.assertEqual(daily(data)["people"][0]["done"][0]["text"], "closed")
        self.assertEqual(daily(data)["counts"]["next"], 0)

    def test_ambiguous_history_rejected(self):
        for data in (
            [row(), row(text="Done: different")],
            [row(), row(user="U1")],
            [row(thread_ts=PARENT), row(thread_ts=A)],
            [row(edited={"ts": PARENT})],
            [row(channel="C1"), row(B, channel="C2")],
            [row(thread_ts=B)],
            [row(subtype="message_deleted")],
            [row(subtype="message_changed")],
            [row(subtype="message_deleted", original_ts=A, deleted_ts=B)],
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                daily(data)

    def test_nonhuman_and_system_lines(self):
        data = [
            row(bot_id="B1"),
            row(subtype="channel_join"),
            row(subtype="bot_message"),
            row(hidden=True),
            {"type": "reaction_added"},
            row(B, subtype="thread_broadcast"),
        ]
        self.assertEqual(daily(data)["counts"]["done"], 1)

    def test_utc_microseconds(self):
        first = "1730591999.999999"
        second = "1730592000.000000"
        self.assertEqual(ticks(second) - ticks(first), 1)
        days = build([row(first), row(second)], "UTC")
        self.assertEqual(sorted(days), ["2024-11-02", "2024-11-03"])
        self.assertEqual(report(days, DAY, "UTC")["people"][0]["done"][0]["ts"], second)

    def test_noncanonical_dates_and_timestamps(self):
        for ts in (
            None,
            1.3,
            "1.3",
            "1.0000000",
            "01.000002",
            "-1.000000",
            "1.000000\n",
        ):
            with self.subTest(ts=ts), self.assertRaises(ValueError):
                daily([row(ts)])
        for day in ("20241103", "2024-W44-7", "2024-11-31", "2024-1-3"):
            with self.subTest(day=day), self.assertRaises(ValueError):
                daily([], day=day)

    def test_section_scope_and_ambiguous_text(self):
        data = "*Today*:\n- pair\n• review\n\n- unsure\n> Done: quoted\nBlocked: none yet\n```\nDone: code\n```"
        self.assertEqual(
            [field for _, field, _ in lines(data)],
            [
                "next",
                "next",
                "review",
                "review",
                "blocked",
                "review",
                "review",
                "review",
            ],
        )
        self.assertEqual(
            list(lines("Done: a:b\n- not tagged")),
            [(1, "done", "a:b"), (2, "review", "- not tagged")],
        )

    def test_reports_are_observations(self):
        (user,) = daily([row(text="Blocked: credentials"), row(B, "Blockers: no.")])[
            "people"
        ]
        self.assertEqual(user["blocked"][0]["text"], "credentials")
        self.assertEqual(user["no_blockers"][0]["ts"], B)

    def test_oversize(self):
        with self.assertRaises(ValueError):
            daily([row(text="x" * 40001)])
        with self.assertRaises(ValueError):
            daily([row()] * 20001)

    def test_edit_cannot_move_between_threads_or_channels(self):
        change = row(B, subtype="message_changed", channel="C1", thread_ts=PARENT)
        for inner in [
            row(thread_ts=A),
            row(channel="C2"),
            row(channel=""),
            row(subtype="file_share"),
            row(bot_id="B1"),
        ]:
            with self.subTest(inner=inner), self.assertRaises(ValueError):
                daily([row(), {**change, "message": inner}], PARENT)

    def test_formatting_no_blocker(self):
        self.assertEqual(
            list(lines("*Blockers:* *none*")), [(1, "no_blockers", "*none*")]
        )
