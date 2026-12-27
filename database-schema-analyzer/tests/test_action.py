import io
import itertools
import json
from pathlib import Path
import secrets
import unittest
from wsgiref.util import setup_testing_defaults

from analyzer import LIMIT, OUTPUT, analyze, application, dependency_groups, validator


def example(name):
    path = Path(__file__).resolve().parents[1] / "examples" / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


class DependencyTests(unittest.TestCase):
    def test_all_directed_graphs_on_three_tables(self):
        nodes = "abc"
        edges = list(itertools.product(nodes, repeat=2))
        for bits in range(1 << len(edges)):
            graph = {n: set() for n in nodes}
            for i, (child, parent) in enumerate(edges):
                if bits & (1 << i):
                    graph[child].add(parent)
            batches, cycles, blocked = dependency_groups(graph, set())
            # Independent transitive closure check including self-edges.
            paths = {(a, b) for a in nodes for b in graph[a]}
            for k in nodes:
                paths |= {(a, b) for a, b in edges if (a, k) in paths and (k, b) in paths}
            loops = {n for n in nodes if (n, n) in paths}
            self.assertEqual({n for group in cycles for n in group}, loops)
            self.assertEqual(set(blocked), {a for a, b in paths if b in loops} - loops)
            for group in cycles:
                expected = {x for x in nodes if (x, group[0]) in paths and (group[0], x) in paths}
                self.assertEqual(set(group), expected)
            seen = set()
            for batch in batches:
                self.assertEqual(batch, sorted(n for n in nodes if n not in seen and graph[n] <= seen))
                seen.update(batch)
            self.assertEqual(seen, set(nodes) - loops - set(blocked))

    def test_extraneous_leading_column_prevents_equality_prefix(self):
        data = example("orders")
        lines = data["tables"][0]
        lines["primary_key"] = ["line_no", "tenant", "order_id"]
        findings = analyze(data)["findings"]
        self.assertEqual([x["code"] for x in findings], ["review_child_index"])
        lines["indexes"] = [["order_id", "tenant", "line_no"]]
        self.assertFalse(analyze(data)["findings"])

    def test_parent_superset_does_not_prove_uniqueness(self):
        data = example("orders")
        orders = data["tables"][1]
        orders["columns"].append("revision")
        orders["primary_key"].append("revision")
        result = analyze(data)
        self.assertEqual(result["blocked"], ["lines"])
        self.assertEqual(result["findings"][0]["code"], "parent_key_unverified")
        orders["unique_keys"] = [["id", "tenant"]]
        self.assertFalse(analyze(data)["blocked"])

    def test_no_declared_primary_key_and_missing_target_column(self):
        data = example("orders")
        data["tables"][-1] = {"name": "stores", "columns": ["other"]}
        result = analyze(data)
        self.assertEqual(result["blocked"], ["lines", "orders"])
        self.assertEqual({f["code"] for f in result["findings"]},
                         {"no_primary_key", "missing_parent_column"})

    def test_semantic_input_errors(self):
        data = example("orders")
        for change in [{"indexes": [["unknown"]]}, {"name": "orders"},
                       {"primary_key": ["missing"]}, {"columns": ["tenant", "tenant"]},
                       {"foreign_keys": [{"parent": "orders", "columns": ["tenant"],
                                          "references": ["tenant", "id"]}]}]:
            data = example("orders")
            data["tables"][0].update(change)
            with self.assertRaises(ValueError):
                analyze(data)


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_urlsafe(32)
        self.handle = application(self.secret)

    def call(self, raw, expect=200, **changes):
        request = {}
        setup_testing_defaults(request)
        request.update({"REQUEST_METHOD": "POST", "PATH_INFO": "/analyze",
                        "CONTENT_TYPE": "application/json; charset=utf-8",
                        "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw),
                        "HTTP_AUTHORIZATION": "Bearer " + self.secret})
        request.update(changes)
        result = {}

        def start(status, headers):
            result.update(code=int(status.split()[0]), headers=dict(headers))

        output = b"".join(self.handle(request, start))
        self.assertEqual(result["code"], expect)
        self.assertEqual(result["headers"]["Cache-Control"], "no-store")
        self.assertEqual(int(result["headers"]["Content-Length"]), len(output))
        self.assertNotIn(self.secret.encode(), output)
        body = json.loads(output)
        (OUTPUT if expect == 200 else validator("Problem")).validate(body)
        return body

    def test_documented_examples(self):
        for case in ("orders", "cycles", "partial"):
            data = example(case)
            self.assertEqual(self.call(json.dumps(data).encode()), analyze(data))

    def test_rejects_sql_rows_and_secrets_without_echoing(self):
        for field in ("sql", "rows", "password", "connection_string"):
            data = example("orders")
            data["tables"][0][field] = "sensitive-input"
            problem = self.call(json.dumps(data).encode(), 400)
            self.assertNotIn("sensitive-input", str(problem))

    def test_authentication_before_input(self):
        for value in ("", "Bearer invalid", "nönascii"):
            self.call(b"not json", 401, HTTP_AUTHORIZATION=value)
        with self.assertRaises(ValueError):
            application("")

    def test_malformed_and_truncated_requests(self):
        for raw in (b"\xff", b"{}", b"[]", b'{"tables":[],"tables":[]}'):
            self.call(raw, 400)
        self.call(b"{}", 400, CONTENT_LENGTH="12")
        self.call(b"{}", 415, CONTENT_TYPE="text/plain")
        self.call(b"{}", 404, REQUEST_METHOD="GET")
        self.call(b"{}", 404, PATH_INFO="/other")

    def test_request_budget(self):
        self.call(b"x" * (LIMIT + 1), 413)

    def test_result_budget(self):
        tables = [{"name": "t" + str(i) + "x" * 50, "columns": ["id"],
                   "foreign_keys": [{"columns": ["id"], "parent": "p" + str(j),
                                     "references": ["id"]} for j in range(10)]}
                  for i in range(28)]
        raw = json.dumps({"tables": tables}).encode()
        self.assertLess(len(raw), LIMIT)
        self.call(raw, 413)
