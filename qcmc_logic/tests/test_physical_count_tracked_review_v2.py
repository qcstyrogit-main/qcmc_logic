from unittest import TestCase
from qcmc_logic.physical_count_tracked_review_plan_v2 import project,plan
class TestTrackedReviewPlan(TestCase):
    def row(self,b,s,l,book,actual):
        return {"batch":b,"serial":s,"location":l,"baseline":book,"actual":actual}
    def test_batch_net_zero_is_not_identity_balance(self):
        p=plan(project([self.row("B1","","A",3,2),self.row("B2","","A",2,3)],[],locations={"A"},serial_required=False))
        self.assertEqual((p["net_qty"],p["shortage_qty"],p["excess_qty"],p["redistribution_qty"]),("0","1","1","0"))
        self.assertFalse(p["posting_authorized"])
    def test_serial_relocation_atomic(self):
        rows=[self.row("","S","A",1,1)]
        changes=[{"batch":"","serial":"S","location":"A","expected":"1","corrected":"0"},
            {"batch":"","serial":"S","location":"B","expected":None,"corrected":"1"}]
        r=project(rows,[changes],locations={"A","B"},serial_required=True)
        self.assertEqual([v["original"] for v in r],["1",None])
        self.assertEqual(plan(r)["redistribution_qty"],"1")
        with self.assertRaisesRegex(ValueError,"Duplicate corrected"):project(rows,[[changes[1]]],locations={"A","B"},serial_required=True)
    def test_stale_unknown_negative(self):
        rows=[self.row("","S","A",1,1)]
        ch={"batch":"","serial":"S","location":"A","expected":"1","corrected":"0"}
        for bad in ({**ch,"expected":"0"},{**ch,"serial":"X"},{**ch,"corrected":"-1"},{**ch,"corrected":"2"}):
            with self.assertRaises(ValueError):project(rows,[[bad]],locations={"A"},serial_required=True)
    def test_batch_redistribution_and_net_loss(self):
        rows=[self.row("B","","A",5,2),self.row("B","","B",1,3)]
        p=plan(project(rows,[],locations={"A","B"},serial_required=False))
        self.assertEqual((p["redistribution_qty"],p["shortage_qty"],p["net_qty"]),("2","1","-1"))
