import io
import json
from pathlib import Path
import secrets
import unittest
from wsgiref.util import setup_testing_defaults

from meeting import LIMIT, OUTPUT, application, validator


def load(name):
    return json.loads((Path(__file__).resolve().parents[1] / "examples" /
                       (name + ".json")).read_text(encoding="utf-8"))


class ActionContract(unittest.TestCase):
    def setUp(self):
        self.key = secrets.token_urlsafe(32)
        self.handler = application(self.key)

    def send(self, payload, expected=200, **overrides):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        env = {}
        setup_testing_defaults(env)
        env.update({"REQUEST_METHOD": "POST", "PATH_INFO": "/review",
                    "HTTP_AUTHORIZATION": "Bearer " + self.key,
                    "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(raw)),
                    "wsgi.input": io.BytesIO(raw)})
        env.update(overrides)
        headers = {}

        def start(status, items):
            self.assertEqual(int(status.split()[0]), expected)
            headers.update(items)

        body = b"".join(self.handler(env, start))
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn(self.key.encode(), body)
        data = json.loads(body)
        (OUTPUT if expected == 200 else validator("Problem")).validate(data)
        return data

    def test_handoff_preserves_verbatim_dates(self):
        result = self.send(load("handoff"))
        draft, = result["open"]
        self.assertEqual(draft["due"], {"value": "next Wednesday", "line": 4})
        self.assertEqual(draft["history"], ["start", "change", "date"])
        self.assertEqual([r["id"] for r in result["review"]], ["idea"])

    def test_late_cancellation_is_review_only(self):
        result = self.send(load("revisions"))
        self.assertEqual(result["open"][0]["owner"]["value"], "方晨")
        self.assertEqual(result["closed"][0]["resolution"], "cancel")
        self.assertEqual(result["review"][0]["reason"], "stale_reference")

    def test_no_implied_owner(self):
        result = self.send(load("closeout"))
        self.assertFalse(result["open"])
        self.assertEqual(result["closed"][0]["resolution"], "done")
        self.assertEqual(result["review"][0]["reason"], "incomplete_assignment")

    def test_distinct_actions_with_same_due_date(self):
        raw = load("handoff")
        raw["lines"].append("Max will check receipts by next Wednesday.")
        raw["events"].append(dict(id="later", line=5, quote=raw["lines"][-1],
                                  kind="create", owner="Max", task="check receipts",
                                  due="next Wednesday"))
        self.assertEqual(len(self.send(raw)["open"]), 2)

    def test_route_auth_and_media_type(self):
        self.send(b"", 404, PATH_INFO="/")
        self.send(b"", 404, REQUEST_METHOD="GET")
        self.send(b"", 401, HTTP_AUTHORIZATION="")
        self.send(b"", 401, HTTP_AUTHORIZATION="Bearer incorrect")
        self.send(b"", 415, CONTENT_TYPE="text/plain")
        with self.assertRaises(ValueError):
            application(None)

    def test_shape_rejection_and_redaction(self):
        raw = load("handoff")
        raw["email"] = "private@example.invalid"
        error = self.send(raw, 400)
        self.assertNotIn("private", str(error))
        self.send(b'{"lines":[],"lines":["x"],"events":[]}', 400)
        self.send(b'{"events":[],"lines":["a\\nb"]}', 400)
        self.send(b"{}", 400, CONTENT_LENGTH="14")
        self.send(b"\xff", 400)

    def test_reordered_events_fail(self):
        raw = load("handoff")
        raw["events"].reverse()
        self.send(raw, 400)

    def test_sizes_are_bounded(self):
        self.send(b" " * (LIMIT + 1), 413)
        note = "李明今天整理表格" * 37
        data = {"lines": [note], "events": [
            dict(id="n" + str(i), line=1, quote=note, kind="create", task=note[:i], owner="李明")
            for i in range(1, 42)
        ]}
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.assertLess(len(raw), LIMIT)
        self.send(raw, 413)
