from unittest import TestCase
from qcmc_logic.physical_count_tracked_review_plan_v2 import plan
from qcmc_logic.physical_count_tracked_redistribution_plan_v2 import split
class TestRedistributionPlan(TestCase):
    def row(self,b,s,l,book,actual):
        return {"batch":b,"serial":s,"location":l,"book":str(book),"effective":str(actual),"variance":str(actual-book)}
    def test_serial_relocation(self):
        p=split(plan([self.row("","S","A",1,0),self.row("","S","B",0,1)]))
        self.assertEqual(p["transfers"],[{"batch":"","serial":"S","source":"A","target":"B","qty":"1"}])
        self.assertFalse(p["shortages"] or p["excesses"] or p["posting_authorized"])
    def test_mixed_identity_residuals(self):
        p=split(plan([self.row("B1","","A",8,2),self.row("B1","","B",0,4),self.row("B2","","A",1,3)]))
        self.assertEqual(p["transfers"],[{"batch":"B1","serial":"","source":"A","target":"B","qty":"4"}])
        self.assertEqual(p["shortages"],[{"batch":"B1","serial":"","location":"A","qty":"2"}])
        self.assertEqual(p["excesses"],[{"batch":"B2","serial":"","location":"A","qty":"2"}])
    def test_multiple_destinations(self):
        rows=[self.row("B","","C",0,3),self.row("B","","B",0,2),self.row("B","","A",5,0)]
        p=split(plan(rows))
        self.assertEqual([(r["target"],r["qty"]) for r in p["transfers"]],[("B","2"),("C","3")])
        self.assertEqual(p,split(plan(list(reversed(rows)))))
    def test_no_cross_serial_offset(self):
        p=split(plan([self.row("","S1","A",1,0),self.row("","S2","B",0,1)]))
        self.assertEqual(len(p["transfers"]),0)
        self.assertEqual(p["shortages"][0]["serial"],"S1")
        self.assertEqual(p["excesses"][0]["serial"],"S2")
    def test_tampered_totals(self):
        p=plan([self.row("B","","A",1,0),self.row("B","","B",0,1)])
        p["identities"][0]["redistribution_qty"]="2"
        with self.assertRaisesRegex(ValueError,"totals mismatch"):split(p)
