from decimal import Decimal
from unittest import TestCase

from qcmc_logic.inventory_balance_v2 import build_count_plan, integrity, quantity


class TestInventoryBalanceV2(TestCase):
    def test_formatted_quantity(self):
        self.assertEqual(quantity("7,549,000.00"), Decimal("7549000"))

    def test_invalid_quantities(self):
        for value in (None, "", "abc", "NaN", "Infinity", True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                quantity(value)

    def test_explicit_zero(self):
        self.assertEqual(quantity("0.000000000"), 0)

    def test_negative_and_overallocated_separately(self):
        result = integrity(100, {"A": 110, "B": -5, "C": 0})
        self.assertEqual(result["positive_qty"], 110)
        self.assertEqual(result["negative_qty"], -5)
        self.assertEqual(result["overallocated_qty"], 5)
        self.assertFalse(result["balanced"])

    def test_partial_preserves_other_locations(self):
        p = build_count_plan(6000, {"A": 1000, "B": 2000, "C": 3000},
                             {"A": 950, "B": 2100})
        self.assertEqual(p["target_qty"], 6050)
        self.assertEqual(p["warehouse_delta"], 50)
        self.assertEqual(p["location_quantities"]["C"], 3000)

    def test_full_requires_explicit_missing_zero(self):
        with self.assertRaisesRegex(ValueError, "Uncounted"):
            build_count_plan(6000, {"A": 1000, "B": 2000, "C": 3000},
                             {"A": 950, "B": 2100}, full_warehouse=True)

    def test_full_explicit_zero(self):
        p = build_count_plan(6000, {"A": 1000, "B": 2000, "C": 3000},
                             {"A": 950, "B": 2100, "C": 0}, full_warehouse=True)
        self.assertEqual(p["target_qty"], 3050)
        self.assertEqual(p["warehouse_delta"], -2950)

    def test_redistribution_no_net_posting(self):
        p = build_count_plan(300, {"A": 100, "B": 200}, {"A": 50, "B": 250})
        self.assertEqual(p["warehouse_delta"], 0)
        self.assertEqual(p["location_deltas"], {"A": -50, "B": 50})

    def test_net_shortage(self):
        p = build_count_plan(6000, {"A": 1000, "B": 2000, "C": 3000},
                             {"A": 800, "B": 2150, "C": 3000}, full_warehouse=True)
        self.assertEqual(p["warehouse_delta"], -50)

    def test_existing_discrepancy_blocks_plan(self):
        for full in (False, True):
            with self.assertRaisesRegex(ValueError, "discrepancies"):
                build_count_plan(100, {"A": 110, "B": -5},
                                 {"A": 90, "B": 10}, full_warehouse=full)

    def test_unallocated_requires_explicit_preservation(self):
        with self.assertRaises(ValueError):
            build_count_plan(100, {"A": 70}, {"A": 60})
        p = build_count_plan(100, {"A": 70}, {"A": 60},
                             preserve_unallocated=True)
        self.assertEqual(p["target_qty"], 90)
        self.assertEqual(p["preserved_unallocated"], 30)

    def test_new_location_and_negative_rejected(self):
        p = build_count_plan(100, {"A": 100}, {"B": 5})
        self.assertEqual(p["target_qty"], 105)
        with self.assertRaises(ValueError):
            build_count_plan(100, {"A": 100}, {"B": -5})
