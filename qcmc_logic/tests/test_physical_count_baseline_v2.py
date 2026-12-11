from unittest import TestCase
from unittest.mock import patch
from datetime import datetime
import frappe

from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector


class TestPhysicalCountBaselineV2(TestCase):
    def test_digest_and_identity(self):
        payload = {"reservation":"R", "warehouse":"WH", "captured_at":"2026-01-01 10:00:00"}
        data = baseline._serialize(payload)
        row = frappe._dict(reservation="R", warehouse="WH",
                           captured_at=datetime(2026,1,1,10),
                           snapshot_json=data, snapshot_sha256=baseline._digest(data))
        self.assertEqual(baseline._verify(row),payload)
        row.snapshot_json += " "
        with self.assertRaisesRegex(ValueError,"checksum"):
            baseline._verify(row)
        row.snapshot_sha256 = baseline._digest(row.snapshot_json)
        row.warehouse = "OTHER"
        with self.assertRaisesRegex(ValueError,"identity"):
            baseline._verify(row)

    def test_explicit_item_scopes_only(self):
        scope = CountScope("WH", Mode.PARTIAL, (Selector("A","L1"), Selector("A","L2"), Selector("B")))
        self.assertEqual(baseline._scope_items(scope),["A","B"])
        for unsupported in (CountScope("WH",Mode.PARTIAL,(Selector(location="L1"),)),):
            with self.assertRaisesRegex(ValueError,"explicit item"):
                baseline._scope_items(unsupported)

    def test_review_uses_stored_baseline(self):
        snapshot = {"warehouse":"WH","mode":"Partial Count",
                    "selectors":[{"item":"I","location":"A"}],
                    "captured_at":"2026-01-01 10:00:00",
                    "items":{"I":{"ledger":{"quantity":"100"},"locations":{"A":"40","B":"60"}}}}
        report = baseline.review_snapshot(snapshot,"I",{"A":"35"})
        self.assertEqual(report["plan"]["target_qty"],95)
        self.assertEqual(report["captured_at"],snapshot["captured_at"])
        self.assertFalse(report["posting_authorized"])

    def test_future_cutoff_rejected(self):
        with patch.object(baseline,"now_datetime",return_value=datetime(2026,1,1)):
            with self.assertRaisesRegex(ValueError,"future"):
                baseline.warehouse_at("I","WH",datetime(2026,1,2))
