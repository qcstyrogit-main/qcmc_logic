"""Pure regional calendar tests; no database writes."""
import unittest
from datetime import datetime, timezone, timedelta
from qcmc_logic.dynamic_reorder_srf import due_slot, region_config, execution_key, ZONE

class TestSRFCalendar(unittest.TestCase):
    def setUp(self):
        self.doc = {"effective_from_iso": "2026-12-02T07:00:00+08:00"}

    def at(self, day, hour, minute=0):
        return datetime(2026, 12, day, hour, minute, tzinfo=ZONE)

    def test_thursday_mindanao_only(self):
        now = self.at(3, 14)
        self.assertEqual(due_slot(now, self.doc, "Mindanao"), now)
        self.assertIsNone(due_slot(now, self.doc, "Luzon"))
        self.assertIsNone(due_slot(now, self.doc, "Visayas"))

    def test_friday_luzon_visayas_only(self):
        now = self.at(4, 14)
        self.assertEqual(due_slot(now, self.doc, "Luzon"), now)
        self.assertEqual(due_slot(now, self.doc, "Visayas"), now)
        self.assertIsNone(due_slot(now, self.doc, "Mindanao"))

    def test_before_cutoff(self):
        self.assertIsNone(due_slot(self.at(3, 13, 59), self.doc, "Mindanao"))

    def test_same_day_recovery(self):
        self.assertEqual(due_slot(self.at(3, 14, 15), self.doc, "Mindanao"), self.at(3, 14))

    def test_no_prior_day_catchup(self):
        self.assertIsNone(due_slot(self.at(5, 14), self.doc, "Visayas"))

    def test_utc_conversion(self):
        now = datetime(2026, 12, 3, 6, tzinfo=timezone.utc)
        self.assertEqual(due_slot(now, self.doc, "Mindanao"), self.at(3, 14))

    def test_activation_after_slot(self):
        self.doc["effective_from_iso"] = "2026-12-03T14:01:00+08:00"
        self.assertIsNone(due_slot(self.at(3, 15), self.doc, "Mindanao"))
        self.assertEqual(due_slot(self.at(10, 14), self.doc, "Mindanao"), self.at(10, 14))

    def test_missing_activation(self):
        self.assertIsNone(due_slot(self.at(3, 14), {}, "Mindanao"))

    def test_config_validation(self):
        with self.assertRaises(ValueError):
            region_config({"luzon_time": "14:00:01"}, "Luzon")
        with self.assertRaises(ValueError):
            region_config({}, "Unknown")
        with self.assertRaises(ValueError):
            region_config({"luzon_weekday": "Invalid"}, "Luzon")

    def test_key_stable_and_scoped(self):
        slot = self.at(4, 14)
        key = execution_key(slot, "Luzon", "CALC-1")
        self.assertEqual(key, execution_key(slot, "Luzon", "CALC-1"))
        self.assertNotEqual(key, execution_key(slot, "Visayas", "CALC-1"))
        self.assertNotEqual(key, execution_key(slot, "Luzon", "CALC-2"))
        self.assertNotEqual(key, execution_key(slot + timedelta(days=7), "Luzon", "CALC-1"))

    def test_naive_clock_rejected(self):
        with self.assertRaises(ValueError):
            due_slot(datetime(2026, 12, 3, 14), self.doc, "Mindanao")

if __name__ == "__main__":
    unittest.main()
