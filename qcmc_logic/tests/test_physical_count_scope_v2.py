from unittest import TestCase

from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector


class TestPhysicalCountScopeV2(TestCase):
    def partial(self, *rules, warehouse="WH"):
        return CountScope(warehouse, Mode.PARTIAL, rules)

    def test_full_scope(self):
        full = CountScope("WH", Mode.FULL)
        self.assertTrue(full.covers("WH", "A", "L1"))
        self.assertFalse(full.covers("OTHER", "A", "L1"))
        self.assertFalse(full.covers("WH", "A", None))

    def test_partial_requires_selection(self):
        with self.assertRaises(ValueError):
            self.partial()
        with self.assertRaises(ValueError):
            Selector()
        with self.assertRaises(ValueError):
            CountScope("WH", Mode.FULL, (Selector(item="A"),))

    def test_item_and_location_selectors(self):
        scope = self.partial(Selector(item="A"), Selector(location="L2"))
        self.assertTrue(scope.covers("WH", "A", "L1"))
        self.assertTrue(scope.covers("WH", "B", "L2"))
        self.assertFalse(scope.covers("WH", "B", "L1"))

    def test_pair_union_not_cross_product(self):
        scope = self.partial(Selector("A", "L1"), Selector("B", "L2"))
        self.assertFalse(scope.covers("WH", "A", "L2"))
        self.assertFalse(scope.covers("WH", "B", "L1"))

    def test_non_overlapping_same_item(self):
        self.assertFalse(self.partial(Selector("A", "L1")).overlaps(
            self.partial(Selector("A", "L2"))))

    def test_non_overlapping_same_location(self):
        self.assertFalse(self.partial(Selector("A", "L1")).overlaps(
            self.partial(Selector("B", "L1"))))

    def test_wildcards_overlap(self):
        item = self.partial(Selector(item="A"))
        loc = self.partial(Selector(location="L2"))
        self.assertTrue(item.overlaps(loc))
        self.assertTrue(loc.overlaps(item))

    def test_full_blocks_any_scope_in_same_warehouse(self):
        full = CountScope("WH", Mode.FULL)
        self.assertTrue(full.overlaps(self.partial(Selector("A", "L1"))))
        self.assertFalse(full.overlaps(self.partial(Selector("A", "L1"), warehouse="OTHER")))

    def test_unknown_location_is_conservative(self):
        scope = self.partial(Selector("A", "L1"))
        self.assertTrue(scope.may_touch_movement("WH", "A", None))
        self.assertTrue(scope.may_touch_movement("WH", None, "L1"))
        self.assertFalse(scope.may_touch_movement("WH", "B", None))
        self.assertFalse(scope.may_touch_movement("WH", "A", "L2"))
        self.assertFalse(scope.may_touch_movement("OTHER", None, None))

    def test_missing_and_outside_counts(self):
        scope = self.partial(Selector(item="A"))
        baseline = {("A", "L1"): 0, ("A", "L2"): 10, ("B", "L1"): 20}
        counted = {("A", "L1"): 0, ("B", "L1"): 20}
        self.assertEqual(scope.missing_counts(baseline, counted), [("A", "L2")])
        self.assertEqual(scope.outside_counts(counted), [("B", "L1")])

    def test_payload_validation_and_deduplication(self):
        scope = CountScope.from_payload("WH", "Partial Count", [
            {"item": " A ", "location": "L1"}, {"item": "A", "location": "L1"}])
        self.assertEqual(scope.selectors, (Selector("A", "L1"),))
        for payload in (None, "A", [{}], [{"unknown": "A"}], [{"item": False}], [{"item": ""}]):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                CountScope.from_payload("WH", "Partial Count", payload)
