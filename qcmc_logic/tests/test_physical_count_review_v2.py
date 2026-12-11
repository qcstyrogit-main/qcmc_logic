from unittest import TestCase

from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector
from qcmc_logic.physical_count_review_v2 import review_item


class TestPhysicalCountReviewV2(TestCase):
    def test_partial_plan_preserves_unaffected(self):
        scope = CountScope("WH", Mode.PARTIAL, (Selector("I", "A"),))
        report = review_item(scope, "I", 100, {"A": 40, "B": 60}, {"A": 35})
        self.assertEqual(report["plan"]["target_qty"], 95)
        self.assertFalse(report["posting_authorized"])

    def test_zero_count_is_reviewed(self):
        scope = CountScope("WH", Mode.FULL)
        report = review_item(scope, "I", 100, {"A": 40, "B": 60}, {"A": 0, "B": 60})
        self.assertEqual(report["blockers"], [])
        self.assertEqual(report["plan"]["warehouse_delta"], -40)

    def test_historical_empty_location_not_missing_inventory_in_partial_count(self):
        scope = CountScope("WH", Mode.PARTIAL, (Selector(item="I"),))
        report = review_item(scope, "I", 100, {"A": 100, "EMPTY": 0}, {"A": 95})
        self.assertEqual(report["blockers"], [])
        self.assertEqual(report["plan"]["location_quantities"]["EMPTY"], 0)

    def test_full_requires_historical_empty_location_confirmation(self):
        scope = CountScope("WH", Mode.FULL)
        report = review_item(scope, "I", 100, {"A": 100, "EMPTY": 0}, {"A": 95})
        self.assertIn("UNCOUNTED_IN_SCOPE", report["blockers"])
        self.assertIsNone(report["plan"])
        report = review_item(scope, "I", 100, {"A": 100, "EMPTY": 0}, {"A": 95, "EMPTY": 0})
        self.assertEqual(report["blockers"], [])
        self.assertEqual(report["plan"]["location_quantities"]["EMPTY"], 0)

    def test_negative_location_not_hidden(self):
        scope = CountScope("WH", Mode.FULL)
        report = review_item(scope, "I", 100, {"A": 110, "B": -10}, {"A": 100})
        self.assertEqual(report["missing_locations"], ["B"])
        self.assertIn("EXISTING_INVENTORY_DISCREPANCY", report["blockers"])
        self.assertIsNone(report["plan"])

    def test_outside_scope_blocks(self):
        scope = CountScope("WH", Mode.PARTIAL, (Selector("I", "A"),))
        report = review_item(scope, "I", 100, {"A": 40, "B": 60}, {"A": 35, "B": 65})
        self.assertIn("COUNT_OUTSIDE_SCOPE", report["blockers"])
        self.assertIsNone(report["plan"])

    def test_empty_or_negative_counts_block(self):
        scope = CountScope("WH", Mode.FULL)
        for counts, code in (({}, "NO_EXPLICIT_COUNTS"), ({"A": -1}, "NEGATIVE_APPROVED_COUNT")):
            report = review_item(scope, "I", 100, {"A": 100}, counts)
            self.assertIn(code, report["blockers"])
            self.assertIsNone(report["plan"])
