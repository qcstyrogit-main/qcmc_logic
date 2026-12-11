from unittest import TestCase
from qcmc_logic.physical_count_full_scope_v2 import manifest,coverage
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode
from qcmc_logic.physical_count_review_v2 import review_item
from qcmc_logic.physical_count_net_posting_v2 import plan_item

class TestFullScopeV2(TestCase):
    def test_zero_negative_and_unallocated_retained(self):
        m=manifest("WH",{"A":{"locations":{"L1":0,"L2":-2}},
                         "B":{"locations":{}}},["L1","L2","L3"])
        self.assertEqual(m["items"],["A","B"])
        self.assertEqual(len(m["required_pairs"]),2)
        self.assertEqual(m["items_without_location_history"],["B"])
        self.assertEqual(m["locations_without_item_history"],["L3"])
        r=coverage(m,{("A","L2"):0},["A","B"],["L1","L2","L3"])
        self.assertEqual(r["missing_pairs"],[{"item":"A","location":"L1"}])
        self.assertEqual(len(r["blockers"]),3)

    def test_full_zero_requires_explicit_count(self):
        scope=CountScope("WH",Mode.FULL)
        old={"warehouse_qty":10,"valuation_rate":10,"locations":{"L1":10,"L2":0}}
        self.assertIn("UNCOUNTED_IN_SCOPE",review_item(scope,"A",10,old["locations"],{"L1":10})["blockers"])
        with self.assertRaisesRegex(ValueError,"Missing explicit"):
            plan_item(scope,"A",old,old,{"L1":10})
        p=plan_item(scope,"A",old,old,{"L1":10,"L2":0})
        self.assertEqual(p["warehouse_delta"],0)

    def test_complete_scope_no_coverage_blocker(self):
        m=manifest("WH",{"A":{"locations":{"L1":10,"L2":0}}},["L1","L2"])
        r=coverage(m,{("A","L1"):10,("A","L2"):0},["A"],["L1","L2"])
        self.assertEqual(r["counted_pairs"],2)
        self.assertEqual(r["blockers"],[])

    def test_item_and_location_drift_detected(self):
        m=manifest("WH",{"A":{"locations":{"L1":10}}},["L1"])
        r=coverage(m,{("A","L1"):10},["A","B"],["L1","L2"])
        self.assertEqual({x["code"] for x in r["blockers"]},{"FULL_WAREHOUSE_ITEM_UNIVERSE_CHANGED","FULL_WAREHOUSE_LOCATION_UNIVERSE_CHANGED"})

    def test_invalid_historical_location_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"not an active"):
            manifest("WH",{"A":{"locations":{"DISABLED":0}}},["L1"])
