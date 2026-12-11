from unittest import TestCase
from qcmc_logic.physical_count_movement_replay_v2 import replay_movements
from qcmc_logic.physical_count_checkpoint_v2 import _hash

class TestMovementReplayV2(TestCase):
    def setUp(self):
        self.before={"counts":"c","ledger_ids":{},"allocation_ids":{},"transfers":{},"outbound_ids":[]}
        self.time="2026-12-01 10:00:01"
        self.cutoff="2026-12-01 10:00:00"
        self.locations={"A":40,"B":60}

    def sle(self,kind="Purchase Receipt",qty=10,location="A"):
        return {"name":"S1","voucher_type":kind,"voucher_no":"V1","voucher_detail_no":"D1",
                "actual_qty":qty,"stock_uom":"PCS","location":location,
                "is_cancelled":0,"posting_datetime":self.time}
    def allocation(self,kind="Stock Entry",qty=10):
        return {"name":"AL1","source_doctype":kind,"source_document":"V1","source_row":"D1",
                "actual_location":"A","actual_qty":qty,"docstatus":1,"parent_status":"Completed",
                "status":"VERIFIED","stock_uom":"PCS","completed_at":self.time}
    def outbound(self,kind,qty=-5,location="A"):
        return {"voucher_type":kind,"reference_name":"V1","movement_time":self.time,"quantity":qty,
                "location":location,"uom":"PCS"}
    def run_replay(self,sle=(),alloc=(),out=(),before=None,**options):
        current={"counts":"c","ledger_ids":{r["name"]:_hash(r) for r in sle},"ledger_rows":list(sle),
                 "allocation_ids":{r["name"]:_hash(r) for r in alloc},"allocation_rows":list(alloc),
                 "transfers":{},"transfer_rows":[],"outbound_ids":[_hash(r) for r in out],"outbound_rows":list(out)}
        return replay_movements(before or self.before,current,self.locations,self.cutoff,"PCS",**options)
    def test_pending_receipt_preserves_located_availability(self):
        r=self.run_replay([self.sle("Stock Entry",10,None)],allow_pending_receipts=True)
        self.assertEqual(r["locations"],self.locations)
        self.assertEqual(r["pending_receipt_qty"],10)
        self.assertEqual(r["warehouse_delta"],10)
        self.assertEqual(r["pending_receipts"][0]["source_row"],"D1")
    def test_completed_allocation_clears_pending_receipt(self):
        r=self.run_replay([self.sle("Stock Entry",10,None)],[self.allocation()],allow_pending_receipts=True)
        self.assertEqual(r["pending_receipt_qty"],0)
        self.assertEqual(r["locations"]["A"],50)
    def test_pending_cannot_fund_issue_or_hide_partial_allocation(self):
        receipt=self.sle("Stock Entry",10,None)
        issue={**self.sle("Stock Entry",-45,None),"name":"S2"}
        with self.assertRaisesRegex(ValueError,"exceeds"):
            self.run_replay([receipt,issue],[],[self.outbound("Stock Entry",-45)],allow_pending_receipts=True)
        with self.assertRaisesRegex(ValueError,"quantity"):
            self.run_replay([receipt],[self.allocation(qty=9)],allow_pending_receipts=True)
    def test_direct_purchase_receipt(self):
        r=self.run_replay([self.sle()])
        self.assertEqual(r["locations"],{"A":50,"B":60})
        self.assertEqual(r["warehouse_delta"],10)
    def test_receipt_plus_allocation_once(self):
        for kind in ("Stock Entry","Warehouse Transfer","Purchase Receipt"):
            r=self.run_replay([self.sle(kind,10,None)],[self.allocation(kind)])
            self.assertEqual(r["locations"]["A"],50)
            self.assertEqual(r["warehouse_delta"],10)
    def test_dimensional_receipt_and_allocation_rejected(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.run_replay([self.sle()],[self.allocation("Purchase Receipt")])
    def test_partial_or_orphan_allocation_rejected(self):
        with self.assertRaisesRegex(ValueError,"quantity"):
            self.run_replay([self.sle("Stock Entry",10,None)],[self.allocation(qty=9)])
        with self.assertRaisesRegex(ValueError,"no exact"):
            self.run_replay([], [self.allocation()])
    def test_outbound_supported_vouchers(self):
        for kind in ("Warehouse Transfer","Delivery Note","Stock Entry"):
            r=self.run_replay([self.sle(kind,-5,None)],[],[self.outbound(kind)])
            self.assertEqual(r["locations"]["A"],35)
            self.assertEqual(r["warehouse_delta"],-5)
    def test_outbound_dimensional_consistent_not_doubled(self):
        r=self.run_replay([self.sle("Stock Entry",-5,"A")],[],[self.outbound("Stock Entry")])
        self.assertEqual(r["locations"]["A"],35)
        with self.assertRaisesRegex(ValueError,"disagrees"):
            self.run_replay([self.sle("Stock Entry",-5,"B")],[],[self.outbound("Stock Entry")])
    def test_partial_and_duplicate_issue_attribution_rejected(self):
        for out in ([self.outbound("Stock Entry",-4)],[self.outbound("Stock Entry")]*2):
            with self.assertRaisesRegex(ValueError,"quantity"):
                self.run_replay([self.sle("Stock Entry",-5,None)],[],out)
    def test_backdated_or_cancelled_ledger_rejected(self):
        for field,value in (("posting_datetime",self.cutoff),("is_cancelled",1),("actual_qty",0)):
            with self.assertRaisesRegex(ValueError,"Unsupported"):
                self.run_replay([{**self.sle(),field:value}])
    def test_historical_ledger_edit_rejected(self):
        with self.assertRaisesRegex(ValueError,"Historical ledger"):
            self.run_replay([self.sle()],before={**self.before,"ledger_ids":{"S1":"old"}})
    def test_unattributed_issue_rejected(self):
        with self.assertRaisesRegex(ValueError,"unattributed"):
            self.run_replay([self.sle("Delivery Note",-5,None)])
