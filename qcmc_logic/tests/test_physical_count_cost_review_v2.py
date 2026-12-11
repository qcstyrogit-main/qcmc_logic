from unittest import TestCase
from decimal import Decimal
from qcmc_logic.api.physical_count_cost_review_v2 import project
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector

class TestCostReviewV2(TestCase):
    def setUp(self):
        self.scope=CountScope("WH",Mode.PARTIAL,(Selector("I","A"),))
        self.snapshot={"items":{"I":{"ledger":{"quantity":"100","valuation_rate":"10"},
                                     "locations":{"A":"40","B":"60"}}}}

    def test_explicit_zero_preserves_original(self):
        p=project(self.scope,self.snapshot,{("I","A"):35},{("I","A"):Decimal(0)},
                  {("I","A"):{"reason":"Verified empty"}})
        self.assertEqual(p["details"][0]["original"],"35")
        self.assertEqual(p["details"][0]["approved"],"0")
        self.assertEqual(p["main_items"][0]["target_qty"],"60")
        self.assertFalse(p["posting_authorized"])

    def test_missing_not_zero(self):
        p=project(self.scope,self.snapshot,{}, {}, {})
        self.assertIsNone(p["details"][0]["approved"])
        self.assertIsNone(p["main_items"][0]["target_qty"])
        self.assertIn("UNCOUNTED_IN_SCOPE",[b["code"] for b in p["blockers"]])

    def test_missed_count_distinguished(self):
        p=project(self.scope,self.snapshot,{}, {("I","A"):Decimal(45)},
                  {("I","A"):{"kind":"Missed Count"}})
        self.assertIsNone(p["details"][0]["original"])
        self.assertEqual(p["main_items"][0]["warehouse_delta"],"5")

    def test_existing_discrepancy_not_count_variance(self):
        self.snapshot["items"]["I"]["ledger"]["quantity"]="90"
        p=project(self.scope,self.snapshot,{("I","A"):Decimal(40)},{("I","A"):Decimal(40)}, {})
        self.assertEqual(p["details"][0]["variance"],"0")
        self.assertEqual(p["main_items"][0]["overallocated"],"10")
        self.assertIsNone(p["main_items"][0]["target_qty"])

    def test_uncaptured_item_blocked(self):
        p=project(self.scope,self.snapshot,{}, {("OTHER","A"):Decimal(1)}, {})
        self.assertIn("ITEM_NOT_IN_BASELINE",[b["code"] for b in p["blockers"]])
