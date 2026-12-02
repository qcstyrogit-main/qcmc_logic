import unittest
from copy import deepcopy
from qcmc_logic.dynamic_reorder_fg_apply import candidate_reason

class TestQuarterlyAuto(unittest.TestCase):
    def setUp(self):
        self.row=dict(demand_period_method="Previous Quarter",status="Preview",reason="",reorder_row="owned",requires_initial_approval=False,new_reorder_row=False,legacy_reorder_rows=[],override=None,unclassified_out=0,total_dispatch=1000,level_change_pct=15,qty_change_pct=-10,policy_snapshot=dict(automatic_update_enabled=1,approval_required=0,increase_limit=30,decrease_limit=20))
    def test_eligible(self):
        self.assertIsNone(candidate_reason(self.row))
    def test_unclassified(self):
        for value in (None,1):
            self.assertIsNotNone(candidate_reason(dict(self.row,unclassified_out=value)))
    def test_no_demand(self):
        self.assertIsNotNone(candidate_reason(dict(self.row,total_dispatch=0)))
    def test_limits(self):
        for change in (None,31,-21):
            self.assertIsNotNone(candidate_reason(dict(self.row,qty_change_pct=change)))
    def test_manual_policy(self):
        self.row["policy_snapshot"]["approval_required"]=1
        self.assertIsNotNone(candidate_reason(self.row))
    def test_automatic_policy_disabled(self):
        self.row["policy_snapshot"]["automatic_update_enabled"]=0
        self.assertIsNotNone(candidate_reason(self.row))
    def test_new_or_unapproved(self):
        for field,value in (("reorder_row",None),("new_reorder_row",True),("requires_initial_approval",True),("legacy_reorder_rows",["legacy"])):
            self.assertIsNotNone(candidate_reason(dict(self.row,**{field:value})))
    def test_review_and_override(self):
        self.assertIsNotNone(candidate_reason(dict(self.row,status="Pending Approval")))
        self.assertIsNotNone(candidate_reason(dict(self.row,override="Override")))
    def test_other_period(self):
        self.assertIsNotNone(candidate_reason(dict(self.row,demand_period_method="Rolling Days")))
