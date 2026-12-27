"""Synthetic plan fixtures. No provider, Terraform process, or external files."""

import copy
import json
import unittest

if __package__:
    from .review import MAX_ACTIONS, MAX_CHANGES, MAX_INDICES, MAX_TOKEN_LENGTH, review_plan
else:
    from review import MAX_ACTIONS, MAX_CHANGES, MAX_INDICES, MAX_TOKEN_LENGTH, review_plan


def record(*actions, **meta):
    return {"change": {"actions": list(actions)}, **meta}


def plan(*records, **sections):
    return {
        "format_version": "1.2",
        "complete": True,
        "errored": False,
        "applyable": True,
        "resource_changes": list(records),
        **sections,
    }


INVALID = "Invalid Terraform plan JSON."
LIMIT = "Terraform plan exceeds review limits."
UNSUPPORTED = "Unsupported Terraform plan format."


class PlanReviewTests(unittest.TestCase):
    def assert_rejected(self, value, message=INVALID):
        with self.assertRaises(ValueError) as caught:
            review_plan(value)
        self.assertEqual(caught.exception.args, (message,))

    def test_operation_order_and_counts(self):
        result = review_plan(plan(
            record("create"), record("update"), record("read"), record("delete"),
            record("delete", "create"), record("create", "delete"), record("no-op"),
            record("forget"), record("create", "forget"), record("delete"),
        ))
        self.assertEqual(result["resource_changes"], {
            "create": 1, "update": 1, "delete": 2, "read": 1, "no_op": 1,
            "delete_then_create": 1, "create_then_delete": 1, "forget": 1,
            "create_then_forget": 1, "unknown": 0, "moved": 0, "imported": 0,
            "deposed_delete": 0, "total": 10,
        })
        positions = result["review_indices"]
        self.assertEqual(positions["delete"], [3, 9])
        self.assertEqual(positions["delete_then_create"], [4])
        self.assertEqual(positions["create_then_delete"], [5])
        self.assertEqual(positions["forget"], [7])
        self.assertEqual(positions["create_then_forget"], [8])
        self.assertNotIn("no_op", positions)
        self.assertEqual(result["warnings"], ["deletes", "forgets"])

    def test_deposed_objects_share_an_address_without_hiding_the_current_update(self):
        addr = "terraform_data.service"
        result = review_plan(plan(
            record("delete", address=addr, deposed="ab12cd34"),
            record("update", address=addr),
            record("delete", address=addr, deposed="deadbeef"),
            record("delete", address="terraform_data.other"),
        ))
        counts = result["resource_changes"]
        self.assertEqual((counts["total"], counts["update"], counts["delete"]), (4, 1, 3))
        self.assertEqual(counts["deposed_delete"], 2)
        self.assertEqual(result["review_indices"]["delete"], [0, 2, 3])
        self.assertEqual(result["review_indices"]["deposed_delete"], [0, 2])
        self.assertEqual(result["warnings"], ["deletes"])
        for token in (addr, "ab12cd34", "deadbeef"):
            self.assertNotIn(token, json.dumps(result))

    def test_deposed_delete_is_a_subset_of_single_deletes_in_each_section(self):
        old = record("delete", deposed="deadbeef")
        result = review_plan(plan(
            record("forget", deposed="abcd1234"), complete=False,
            resource_drift=[old],
            deferred_changes=[{"reason": "deferred", "resource_change": old}],
        ))
        for section in ("resource_drift", "deferred_changes"):
            self.assertEqual(result[section]["deposed_delete"], 1)
        self.assertEqual(result["resource_changes"]["deposed_delete"], 0)
        self.assertEqual(result["review_indices"]["deposed_delete"], [])
        self.assertNotIn("deletes", result["warnings"])

    def test_forgetting_does_not_destroy_an_object(self):
        result = review_plan(plan(record("forget"), record("create", "forget")))
        self.assertEqual(result["resource_changes"]["delete"], 0)
        self.assertEqual(result["warnings"], ["forgets"])

    def test_moves_and_imports_are_independent_markers(self):
        first = record("no-op", previous_address="prior")
        second = record("update", previous_address="old")
        third = record("no-op")
        second["change"]["importing"] = {"id": "opaque"}
        third["change"]["importing"] = {"identity": {"secret": 42}}
        result = review_plan(plan(first, second, third))
        counts = result["resource_changes"]
        self.assertEqual((counts["total"], counts["no_op"], counts["update"]), (3, 2, 1))
        self.assertEqual((counts["moved"], counts["imported"]), (2, 2))
        self.assertEqual(result["review_indices"]["moved"], [0, 1])
        self.assertEqual(result["review_indices"]["imported"], [1, 2])

    def test_outputs_only_plan_and_unknown_output_actions(self):
        result = review_plan({
            "format_version": "1.10",
            "output_changes": {
                "a": {"actions": ["create"]}, "b": {"actions": ["update"]},
                "c": {"actions": ["delete"]}, "d": {"actions": ["no-op"]},
                "e": {"actions": ["read"]}, "f": {"actions": ["delete", "create"]},
            },
        })
        self.assertEqual(result["output_changes"], {
            "total": 6, "create": 1, "update": 1, "delete": 1, "no_op": 1, "unknown": 2,
        })
        self.assertEqual(result["resource_changes"]["total"], 0)
        self.assertEqual(result["warnings"], ["missing_flags", "unknown_actions"])

    def test_drift_and_deferrals_never_count_as_planned_deletion(self):
        deferred = record("delete", "create")
        deferred["change"]["importing"] = {"unknown": True}
        result = review_plan(plan(
            record("read"), complete=False,
            resource_drift=[record("delete"), record("update")],
            deferred_changes=[{"reason": "instance_count_unknown", "resource_change": deferred}],
        ))
        self.assertEqual(result["resource_changes"]["total"], 1)
        self.assertEqual(result["resource_drift"]["delete"], 1)
        self.assertEqual(result["deferred_changes"]["delete_then_create"], 1)
        self.assertEqual(result["deferred_changes"]["imported"], 1)
        self.assertEqual(result["review_indices"]["delete_then_create"], [])
        self.assertEqual(result["warnings"], ["incomplete", "deferred", "drift"])

    def test_invocations_receive_separate_attention(self):
        result = review_plan(plan(
            complete=False, action_invocations=[{"address": "opaque"}],
            deferred_action_invocations=[{"reason": "unknown", "action_invocation": {"address": "opaque"}}],
        ))
        self.assertEqual(result["action_invocations"], 1)
        self.assertEqual(result["deferred_action_invocations"], 1)
        self.assertEqual(result["warnings"], ["incomplete", "deferred", "action_invocations"])

    def test_partial_and_failed_plans_retain_evidence(self):
        result = review_plan(plan(record("delete"), complete=False, errored=True, applyable=False))
        self.assertEqual(result["flags"], {"errored": True, "complete": False, "applyable": False})
        self.assertEqual(result["warnings"], ["errored", "incomplete", "not_applyable", "deletes"])
        self.assertEqual(result["review_indices"]["delete"], [0])
        self.assertIn("errored", review_plan({"format_version": "1.2", "errored": True})["warnings"])

    def test_old_plans_do_not_inherit_modern_flags(self):
        result = review_plan({"format_version": "1.0", "planned_values": {}})
        self.assertEqual(result["flags"], {"complete": None, "errored": None, "applyable": None})
        self.assertIn("missing_flags", result["warnings"])
        self.assertNotIn("safe", result)

    def test_ambiguous_flags_and_metadata_only_plans(self):
        for value in (
            plan(), plan(record("no-op")), plan(record("create"), errored=True),
            plan(record("read"), deferred_changes=[
                {"reason": "unknown", "resource_change": record("update")},
            ]),
        ):
            self.assertIn("ambiguous", review_plan(value)["warnings"])
        moved = plan(record("no-op", previous_address="before"))
        imported = plan({"change": {"actions": ["no-op"], "importing": {"id": "id"}}})
        output_only = plan(output_changes={"x": {"actions": ["update"]}})
        for value in (moved, imported, output_only, plan(applyable=False)):
            self.assertNotIn("ambiguous", review_plan(value)["warnings"])

    def test_unknown_action_and_unrecognized_sequences_are_not_no_ops(self):
        result = review_plan(plan(
            record("future-action"), record("delete", "future"), record("forget", "create"),
            record("no-op", "no-op"), record("update", "create", "delete"),
        ))
        self.assertEqual(result["resource_changes"]["unknown"], 5)
        self.assertEqual(result["resource_changes"]["no_op"], 0)
        self.assertEqual(result["review_indices"]["unknown"], list(range(5)))
        self.assertEqual(result["warnings"], ["unknown_actions", "deletes", "forgets"])

    def test_never_echoes_controlled_content_or_mutates_plan(self):
        def with_marker(marker):
            entry = record(
                marker, address=marker, module_address=marker, previous_address=marker,
                provider_name=marker, type=marker, name=marker, index=marker,
            )
            entry["change"].update({
                "before": {marker: marker}, "after": [marker], "after_sensitive": False,
                "after_unknown": {marker: True}, "replace_paths": [[marker]],
                "importing": {"id": marker}, "generated_config": marker,
            })
            return plan(
                entry, variables={marker: {"value": marker}}, planned_values={marker: marker},
                output_changes={marker: {"actions": [marker], "after": marker}},
                resource_drift=[entry], deferred_changes=[{"reason": marker, "resource_change": entry}],
                action_invocations=[{"address": marker, "config_values": {marker: marker}}],
                extra_future_section={marker: marker},
            )

        value = with_marker("PRIVATE-CANARY-123")
        original = copy.deepcopy(value)
        report = review_plan(value)
        self.assertEqual(value, original)
        self.assertNotIn("PRIVATE-CANARY", json.dumps(report))
        self.assertEqual(report, review_plan(with_marker("OTHER-SECRET")))
        self.assertEqual(report, json.loads(json.dumps(report)))

    def test_output_permutations_do_not_change_summary(self):
        changes = {"b": {"actions": ["delete"]}, "a": {"actions": ["create"]}}
        first = review_plan(plan(output_changes=changes))
        second = review_plan(plan(output_changes=dict(reversed(list(changes.items())))))
        self.assertEqual(json.dumps(first), json.dumps(second))

    def test_not_a_plan(self):
        for value in (None, 1, [], {}, {"format_version": "1.2"},
                      {"format_version": "1.0", "values": {}}, plan(values={}),
                      {"format_version": "1.2", "terraform_version": "1.13.5"}):
            with self.subTest(value_type=type(value).__name__):
                self.assert_rejected(value)

    def test_format_version_is_exact_and_never_echoed(self):
        for version in ("0.9", "2.0", "1", "1.2.3", "1.dev", "1.2\n", "1.２", "PRIVATE"):
            self.assert_rejected(plan(format_version=version), UNSUPPORTED)
        for version in (None, 1.2, True, {}, []):
            self.assert_rejected(plan(format_version=version))

    def test_flag_types_are_strict(self):
        for key in ("complete", "errored", "applyable"):
            for invalid in (None, 0, 1, [], {}, "false"):
                self.assert_rejected(plan(**{key: invalid}))

    def test_collection_shapes(self):
        for key in ("resource_changes", "resource_drift", "deferred_changes",
                    "action_invocations", "deferred_action_invocations"):
            for invalid in (None, False, {}, "x", (), [None], [[]], [1], [{}]):
                self.assert_rejected(plan(**{key: invalid}))
        for key in ("planned_values", "variables", "configuration", "prior_state",
                    "proposed_unknown", "output_changes"):
            for invalid in (None, False, [], "private"):
                self.assert_rejected(plan(**{key: invalid}))

    def test_malformed_actions_are_rejected_across_sections(self):
        for actions in (None, True, "delete", [], {}, ["  "], [1], [None], [[]], [{}], ["delete", False]):
            bad = {"change": {"actions": actions}}
            self.assert_rejected(plan(bad))
            self.assert_rejected(plan(resource_drift=[bad]))
            self.assert_rejected(plan(output_changes={"private": bad["change"]}))
            self.assert_rejected(plan(deferred_changes=[{"reason": "unknown", "resource_change": bad}]))

    def test_malformed_metadata_and_wrong_nesting(self):
        for key in ("address", "previous_address", "provider_name", "mode", "name", "type", "module_address", "deposed"):
            for invalid in (None, False, [], {}, ""):
                self.assert_rejected(plan(record("no-op", **{key: invalid})))
        for metadata in (True, None, [], "private", {"id": 1}, {"unknown": 1}):
            self.assert_rejected(plan({"change": {"actions": ["no-op"], "importing": metadata}}))
        self.assert_rejected(plan({"change": {"actions": ["no-op"], "previous_address": "x"}}))
        self.assert_rejected(plan(record("no-op", importing={"id": "x"})))
        for key in (None, "", 1):
            self.assert_rejected(plan(output_changes={key: {"actions": ["create"]}}))
        self.assert_rejected(plan(deferred_changes=[{"reason": [], "resource_change": record("no-op")}]))
        self.assert_rejected(plan(deferred_action_invocations=[{"reason": "unknown", "action_invocation": {}}]))

    def test_bad_index_and_header_types_are_rejected(self):
        for index in (False, 1.0, -2, {}, [], None):
            self.assert_rejected(plan(record("read", index=index)))
        self.assert_rejected(plan(record("read", index_unknown=1)))
        self.assert_rejected(plan(terraform_version=3))
        self.assert_rejected(plan(timestamp=[]))
        for index in (0, 1, "", "private"):
            result = review_plan(plan(record("read", index=index)))
            self.assertEqual(result["review_indices"]["read"], [0])

    def test_index_limit_does_not_limit_validation_or_counts(self):
        entries = [record("delete")] * MAX_INDICES
        self.assertFalse(review_plan(plan(*entries))["indices_truncated"])
        entries.append(record("delete"))
        result = review_plan(plan(*entries))
        self.assertEqual(result["resource_changes"]["delete"], MAX_INDICES + 1)
        self.assertEqual(result["review_indices"]["delete"], list(range(MAX_INDICES)))
        self.assertTrue(result["indices_truncated"])
        self.assert_rejected(plan(*entries, {"change": {}}))

    def test_work_and_action_limits_are_enforced(self):
        entries = [record("create")] * MAX_CHANGES
        result = review_plan(plan(resource_changes=entries))
        self.assertEqual(result["resource_changes"]["total"], MAX_CHANGES)
        self.assertLess(len(json.dumps(result)), 2048)
        self.assert_rejected(plan(resource_changes=entries, resource_drift=[record("read")]), LIMIT)
        self.assert_rejected(plan(record(*(["update"] * (MAX_ACTIONS + 1)))), LIMIT)
        self.assert_rejected(plan(record("x" * (MAX_TOKEN_LENGTH + 1))), LIMIT)


if __name__ == "__main__":
    unittest.main()
