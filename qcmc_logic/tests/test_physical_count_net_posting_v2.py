from unittest import TestCase

from qcmc_logic.physical_count_net_posting_v2 import plan_item, batch_plan
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector


class TestPhysicalCountNetPostingV2(TestCase):
    def setUp(self):
        self.scope = CountScope("WH",Mode.PARTIAL,(Selector(item="I"),))
        self.old = {"warehouse_qty":100,"locations":{"A":40,"B":60},"valuation_rate":10}

    def test_offset_location_changes_only_one_net_issue(self):
        p=plan_item(self.scope,"I",self.old,self.old,{"A":20,"B":75})
        self.assertEqual(p["warehouse_delta"],-5)
        self.assertEqual(p["target_qty"],95)
        self.assertEqual(p["posting_action"],"Material Issue")
        self.assertEqual(p["location_deltas"],{"A":-20,"B":15})

    def test_zero_net_has_no_ledger_action(self):
        p=plan_item(self.scope,"I",self.old,self.old,{"A":20,"B":80})
        self.assertIsNone(p["posting_action"])
        self.assertEqual(p["warehouse_delta"],0)

    def test_positive_net_receipt(self):
        p=plan_item(self.scope,"I",self.old,self.old,{"A":30,"B":80})
        self.assertEqual(p["posting_action"],"Material Receipt")
        self.assertEqual(p["estimated_value_delta"],100)

    def test_unrelated_location_movement_preserved(self):
        scope=CountScope("WH",Mode.PARTIAL,(Selector("I","A"),))
        live={"warehouse_qty":120,"locations":{"A":40,"B":80},"valuation_rate":10}
        p=plan_item(scope,"I",self.old,live,{"A":35})
        self.assertEqual(p["target_qty"],115)
        self.assertEqual(p["location_quantities"]["B"],80)

    def test_counted_location_drift_blocked(self):
        live={"warehouse_qty":100,"locations":{"A":41,"B":59},"valuation_rate":10}
        with self.assertRaisesRegex(ValueError,"changed since cutoff"):
            plan_item(self.scope,"I",self.old,live,{"A":40,"B":60})

    def test_outside_and_missing_counts_rejected(self):
        scope=CountScope("WH",Mode.PARTIAL,(Selector("I","A"),))
        with self.assertRaisesRegex(ValueError,"outside"):
            plan_item(scope,"I",self.old,self.old,{"B":60})
        with self.assertRaisesRegex(ValueError,"Missing"):
            plan_item(self.scope,"I",self.old,self.old,{"A":0})

    def test_explicit_zero_valid(self):
        p=plan_item(self.scope,"I",self.old,self.old,{"A":0,"B":60})
        self.assertEqual(p["target_qty"],60)

    def test_existing_discrepancies_blocked(self):
        live={"warehouse_qty":100,"locations":{"A":41,"B":60},"valuation_rate":10}
        with self.assertRaisesRegex(ValueError,"discrepancy"):
            plan_item(self.scope,"I",self.old,live,{"A":40,"B":60})

    def test_zero_valuation_requires_controlled_override(self):
        old={"warehouse_qty":0,"locations":{},"valuation_rate":0}
        with self.assertRaisesRegex(ValueError,"valid valuation"):
            plan_item(self.scope,"I",old,old,{"A":5})
        with self.assertRaisesRegex(ValueError,"reason"):
            plan_item(self.scope,"I",old,old,{"A":5},override_rate=10)
        p=plan_item(self.scope,"I",old,old,{"A":5},override_rate=10,override_reason="Verified receipt cost")
        self.assertEqual(p["estimated_value_delta"],50)
        self.assertFalse(p["posting_authorized"])

    def test_negative_adjustment_cannot_override_valuation(self):
        with self.assertRaisesRegex(ValueError,"positive"):
            plan_item(self.scope,"I",self.old,self.old,{"A":30,"B":60},override_rate=99,override_reason="Invalid")

    def test_batch_keeps_separate_skus(self):
        scope=CountScope("WH",Mode.FULL)
        p=batch_plan(scope,{"I":self.old,"J":self.old},{"I":self.old,"J":self.old},
                     {"I":{"A":30,"B":60},"J":{"A":50,"B":60}})
        self.assertEqual(len(p["issues"]),1)
        self.assertEqual(len(p["receipts"]),1)
        self.assertEqual(len(p["main_items"]),2)

    def test_batch_requires_complete_matching_inputs(self):
        with self.assertRaisesRegex(ValueError,"matching"):
            batch_plan(self.scope,{"I":self.old},{"I":self.old},{})
