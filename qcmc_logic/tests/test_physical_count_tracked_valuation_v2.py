from unittest import TestCase
from qcmc_logic.physical_count_tracked_valuation_v2 import value_state,shortage_contract,verify_issue,receipt_contract,verify_receipt

class TestTrackedValuation(TestCase):
    def row(self,b,s,q,v):
        return {"actual_qty":q,"value_delta":v,"entries":[{"batch":b,"serial":s,"qty":q,"value":v}]}
    def test_batch_exact_cost_not_warehouse_average(self):
        rows=[self.row("B1","",3,30),self.row("B2","",3,90)]
        before=value_state(rows,6,120,serial_required=False)
        c=shortage_contract(before,"B2","",1)
        self.assertEqual(c["value_delta"],-30)
        after=value_state(rows+[self.row("B2","",-1,-30)],5,90,serial_required=False)
        self.assertTrue(verify_issue(before,c,after,-30))
    def test_wrong_native_value_rejected(self):
        rows=[self.row("","S1",1,10),self.row("","S2",1,30)]
        before=value_state(rows,2,40,serial_required=True)
        c=shortage_contract(before,"","S2",1)
        after=value_state([self.row("","S1",1,20)],1,20,serial_required=True)
        with self.assertRaises(ValueError):verify_issue(before,c,after,-20)
    def test_heterogeneous_batch_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"Heterogeneous"):
            value_state([self.row("B","",1,10),self.row("B","",1,20)],2,30,serial_required=False)
    def test_bundle_value_mismatch(self):
        row=self.row("","S1",1,10);row["value_delta"]=15
        with self.assertRaisesRegex(ValueError,"disagrees"):value_state([row],1,15,serial_required=True)
    def test_excess_requires_approved_cost_and_identity(self):
        before=value_state([self.row("B","",2,20)],2,20,serial_required=False)
        for rate,reason in [(0,"x"),(20,"x"),(10,"")]:
            with self.assertRaises(ValueError):receipt_contract(before,"B","",1,rate,reason)
        c=receipt_contract(before,"B","",1,10,"Documented fixture")
        after=value_state([self.row("B","",3,30)],3,30,serial_required=False)
        self.assertTrue(verify_receipt(before,c,after,10))
    def test_duplicate_serial_receipt_blocked(self):
        before=value_state([self.row("","S1",1,10)],1,10,serial_required=True)
        with self.assertRaises(ValueError):receipt_contract(before,"","S1",1,10,"Duplicate")
