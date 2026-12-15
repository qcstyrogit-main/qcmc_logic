from unittest import TestCase
from qcmc_logic.physical_count_location_correction_v2 import corrected_projection

class TestLocationCorrectionV2(TestCase):
    def test_preserves_ledger_and_original(self):
        before={"A":120,"B":-5}
        p=corrected_projection(100,before,{"A":100,"B":0})
        self.assertEqual(p["original_locations"],before)
        self.assertEqual(p["locations"],{"A":100,"B":0})
        self.assertEqual(p["location_deltas"],{"A":-20,"B":5})
        self.assertEqual(p["warehouse_delta"],0)
        self.assertFalse(p["global_balance_applied"])
        self.assertFalse(p["stock_posting_authorized"])
        self.assertTrue(p["integrity"]["balanced"])

    def test_unallocated_explicit_location(self):
        p=corrected_projection(100,{"A":90},{"A":90,"B":10})
        self.assertEqual(p["location_deltas"]["B"],10)

    def test_omission_negative_and_imbalance_rejected(self):
        for locations in ({"A":100},{"A":105,"B":-5},{"A":90,"B":0}):
            with self.assertRaises(ValueError):
                corrected_projection(100,{"A":120,"B":-5},locations)
