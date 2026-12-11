from unittest import TestCase
from qcmc_logic.physical_count_discrepancy_v2 import requirements,propose

class TestDiscrepancyV2(TestCase):
    def change(self,location,previous,quantity):
        return {"location":location,"expected_previous":previous,
                "proposed_quantity":quantity,"reason":"Investigated allocation",
                "evidence_reference":"TEST-REFERENCE"}
    def test_existing_gap_is_not_stock_adjustment(self):
        state=requirements(100,{"A":120,"B":-5})
        self.assertEqual(state["required_location_net_change"],-15)
        self.assertEqual(state["negative_locations"],{"B":-5})
        self.assertFalse(state["posting_authorized"])
    def test_explicit_evidence_backed_proposal_balances_math_only(self):
        original={"A":120,"B":-5}
        plan=propose(100,original,[self.change("A",120,100),self.change("B",-5,0)])
        self.assertTrue(plan["mathematically_balanced"])
        self.assertEqual(plan["warehouse_delta"],0)
        self.assertFalse(plan["resolution_authorized"])
        self.assertFalse(plan["evidence_verified"])
        self.assertEqual(original,{"A":120,"B":-5})
    def test_unresolved_negative_not_balanced(self):
        plan=propose(100,{"A":120,"B":-5},[self.change("A",120,105)])
        self.assertFalse(plan["mathematically_balanced"])
    def test_missing_evidence_rejected(self):
        row=self.change("A",120,100);row["evidence_reference"]=""
        with self.assertRaisesRegex(ValueError,"evidence"):
            propose(100,{"A":120},[row])
    def test_stale_and_duplicate_corrections_rejected(self):
        for rows in ([self.change("A",119,100)],[self.change("A",120,110),self.change("A",120,100)]):
            with self.assertRaises(ValueError):
                propose(100,{"A":120},rows)
    def test_unallocated_requires_explicit_location(self):
        plan=propose(100,{"A":90},[self.change("B",0,10)])
        self.assertTrue(plan["mathematically_balanced"])
        self.assertEqual(plan["warehouse_delta"],0)
