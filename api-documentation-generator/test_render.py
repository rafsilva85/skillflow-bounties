"""Tests for the generated contract, independent of the MCP transport."""

import copy
import json
import unittest
from pathlib import Path

from render import generate

EXAMPLES = Path(__file__).parent / "examples"


def example(name):
    return json.loads((EXAMPLES / (name + ".json")).read_text(encoding="utf-8"))


class DocumentationTests(unittest.TestCase):
    def test_operations_override_by_name_and_location_without_mutating_path(self):
        doc = example("orders")
        path = doc["paths"]["/orders"]
        path["post"] = {"responses": {"202": {"description": "Accepted"}}}
        path["get"]["parameters"].append(
            {"in": "header", "name": "limit", "schema": {"type": "string"}}
        )
        before = copy.deepcopy(doc)
        markdown = generate(doc, "paths")
        get, rest = markdown.split("### `POST /orders")
        self.assertEqual(1, get.count("query `limit"))
        self.assertIn("header `limit", get)
        self.assertIn("maximum `50", get)
        self.assertNotIn("maximum `100", get)
        self.assertIn("maximum `100", rest)
        self.assertIn("cancelled", get)
        self.assertEqual(doc, before)

    def test_document_receiver_separately_from_registration(self):
        spec = example("subscriptions")
        inbound = generate(spec, "paths")
        callback = generate(spec, "callbacks")
        self.assertIn("Consumer → provider", inbound)
        self.assertIn("201", inbound)
        self.assertNotIn("204", inbound)
        self.assertIn("Triggered by `POST /subscriptions", callback)
        self.assertIn("Provider → consumer", callback)
        self.assertIn("POST {$request.body#/callbackUrl}", callback)
        self.assertIn("204", callback)
        self.assertNotIn("201", callback)
        self.assertNotIn("trackingNumber", inbound)

    def test_example_output_matches_documentation(self):
        self.assertEqual(
            generate(example("subscriptions")),
            (EXAMPLES / "subscriptions.md").read_text(encoding="utf-8"),
        )

    def test_response_annotation_overrides_shared_description_only_here(self):
        doc = example("orders")
        doc["paths"]["/orders"]["get"]["responses"]["400"]["description"] = "Bad filter"
        output = generate(doc, "paths")
        self.assertEqual(1, output.count("Bad filter"))
        self.assertEqual(1, output.count("could not be resolved"))
        self.assertEqual(2, output.count("`message` · required"))

    def test_webhooks_only_and_shared_path_item(self):
        spec = example("events")
        output = generate(spec)
        for token in ("POST order.created", "POST order.cancelled"):
            self.assertIn(token, output)
        for token in ("202", "X-Event-Id", "X-Receipt-Id"):
            self.assertEqual(2, output.count(token))
        self.assertNotIn("order.created", generate(spec, "callbacks"))

    def test_direction_and_nullability_are_distinct_from_presence(self):
        doc = example("orders")
        schema = doc["components"]["schemas"]["Order"]
        schema["properties"].update(
            tracking={"type": ["string", "null"]},
            internal={"type": "string", "writeOnly": True},
            stamp={"type": "string", "readOnly": True},
        )
        schema["required"].append("tracking")
        doc["paths"]["/orders"]["post"] = {
            "requestBody": {"content": {"application/json": {"schema": schema}}},
            "responses": {"204": {"description": "Stored"}},
        }
        write, read = generate(doc, "paths").split("### `POST /orders")[1].split("### ")
        for part in (write, read):
            self.assertIn("`tracking` · required · `string` or `null`", part)
        self.assertIn("`internal`", write)
        self.assertNotIn("`internal`", read)
        self.assertIn("`stamp`", read)
        self.assertNotIn("`stamp`", write)

    def test_escaped_pointer_and_markup_are_literal(self):
        doc = example("events")
        routes = doc["components"]["pathItems"]
        routes["a/b~c d"] = routes.pop("OrderDelivery")
        doc["webhooks"] = {"event": {"$ref": "#/components/pathItems/a~1b~0c%20d"}}
        doc["info"]["title"] = "A `quote`\n# [link](file)"
        text = generate(doc)
        self.assertTrue(text.startswith("# `` A `quote` # [link](file) ``"))
        self.assertIn("X-Receipt-Id", text)

    def test_references_fail_closed(self):
        for ref in (
            "#/webhooks/order.created",
            "#/absent",
            "other.json#/test",
            "https://example.invalid/definition",
            "#/invalid~2escape",
        ):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                doc = example("events")
                doc["webhooks"]["order.created"] = {"$ref": ref}
                generate(doc)

    def test_duplicate_parameter_and_optional_path_parameter_are_rejected(self):
        doc = example("orders")
        path = doc["paths"]["/orders"]
        path["parameters"] *= 2
        with self.assertRaises(ValueError):
            generate(doc)
        doc = example("orders")
        doc["components"]["parameters"]["OrderNumber"]["required"] = False
        with self.assertRaises(ValueError):
            generate(doc)

    def test_no_fabricated_response_or_expanded_composition(self):
        doc = example("orders")
        doc["paths"]["/orders"]["get"].pop("responses")
        doc["components"]["schemas"]["OrderStatus"] = {
            "oneOf": [{"type": "number"}, {"type": "string"}]
        }
        text = generate(doc, "paths")
        self.assertIn("No response documented.", text)
        self.assertIn("complex schema", text)

    def test_invalid_version_and_excessive_expansion(self):
        doc = example("events")
        doc["openapi"] = "3.0.3"
        with self.assertRaises(ValueError):
            generate(doc)
        doc = example("events")
        doc["webhooks"] = {str(i): doc["webhooks"]["order.created"] for i in range(500)}
        with self.assertRaises(ValueError):
            generate(doc)


if __name__ == "__main__":
    unittest.main()
