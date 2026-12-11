from unittest import TestCase
from qcmc_logic.physical_count_tracked_location_v2 import replay

class TestTrackedLocationV2(TestCase):
    def run_serial(self,alloc,transfers=()):
        facts=[{"ledger":"SLE","voucher_type":"Stock Entry","voucher_no":"SE","source_row":"ROW",
            "posting_datetime":"2026-01-01 10:00:00","actual_qty":2,"location":None,
            "entries":[{"serial":"S1","qty":1},{"serial":"S2","qty":1}]}]
        return replay(facts,2,alloc,transfers,batch_required=False,serial_required=True,stock_uom="PCS")
    def allocation(self,name,loc,q):
        return {"name":name,"docstatus":1,"parent_status":"Completed","status":"VERIFIED",
            "stock_uom":"PCS","actual_location":loc,"actual_qty":q,"completed_at":"2026-01-01 11:00:00",
            "source_doctype":"Stock Entry","source_document":"SE","source_row":"ROW"}
    def transfer(self,serial="S1",source="A",target="B"):
        return {"docstatus":1,"stock_entry":None,"source_location":source,"target_location":target,
            "quantity":1,"uom":"PCS","batch_no":"","serial_nos":serial,"transferred_at":"2026-01-01 12:00:00"}
    def test_serial_receipt_single_location(self):
        r=self.run_serial([self.allocation("A1","A",2)])
        self.assertEqual([(x["serial"],x["location"]) for x in r["identity_balances"]],[("S1","A"),("S2","A")])
    def test_serial_split_blocked(self):
        with self.assertRaisesRegex(ValueError,"Ambiguous split"):
            self.run_serial([self.allocation("A1","A",1),self.allocation("A2","B",1)])
    def test_partial_and_duplicate_allocation_blocked(self):
        for rows in ([self.allocation("A1","A",1)],[self.allocation("A1","A",1)]*2):
            with self.assertRaises(ValueError):self.run_serial(rows)
    def test_exact_serial_transfer(self):
        r=self.run_serial([self.allocation("A1","A",2)],[self.transfer()])
        self.assertEqual([(x["serial"],x["location"]) for x in r["identity_balances"]],[("S1","B"),("S2","A")])
    def test_wrong_serial_or_duplicate_transfer(self):
        for moves in ([self.transfer("S9")],[self.transfer(),self.transfer()],[self.transfer(source="B",target="A")]):
            with self.assertRaisesRegex(ValueError,"source identity"):self.run_serial([self.allocation("A1","A",2)],moves)
    def test_single_batch_split(self):
        facts=[{"ledger":"SLE","voucher_type":"Stock Entry","voucher_no":"SE","source_row":"ROW","posting_datetime":"2026-01-01 10:00:00","actual_qty":3,"location":None,"entries":[{"batch":"B1","qty":3}]}]
        r=replay(facts,3,[self.allocation("A1","A",1),self.allocation("A2","B",2)],[],batch_required=True,serial_required=False,stock_uom="PCS")
        self.assertEqual([(x["batch"],x["location"],x["quantity"]) for x in r["identity_balances"]],[("B1","A",1),("B1","B",2)])
    def test_unmatched_stock_entry_linked_transfer_rejected(self):
        t=self.transfer();t["stock_entry"]="SE-2"
        with self.assertRaisesRegex(ValueError,"two native ledger legs"):self.run_serial([self.allocation("A1","A",2)],[t])
    def test_linked_pair_replayed_once(self):
        from qcmc_logic.physical_count_tracked_native_movement_v2 import match
        facts=[{"ledger":"R","voucher_type":"Stock Entry","voucher_no":"SE","source_row":"ROW","posting_datetime":"2026-01-01 10:00:00","actual_qty":2,"location":None,"entries":[{"serial":"S1","qty":1},{"serial":"S2","qty":1}]}]
        for name,loc,q in (("OUT","A",-1),("IN","B",1)):
            facts.append({"ledger":name,"voucher_type":"Stock Entry","voucher_no":"SE-2","source_row":"MOVE","posting_datetime":"2026-01-01 12:00:00","actual_qty":q,"location":loc,"entries":[{"serial":"S1","qty":q}]})
        t=self.transfer();t["stock_entry"]="SE-2"
        r=replay(facts,2,[self.allocation("A1","A",2)],[t],batch_required=False,serial_required=True,stock_uom="PCS")
        self.assertEqual([(x["serial"],x["location"]) for x in r["identity_balances"]],[("S1","B"),("S2","A")])
        facts[-1]["entries"]=[{"serial":"S2","qty":1}]
        with self.assertRaisesRegex(ValueError,"native identity mismatch"):match(facts,[t],batch_required=False,serial_required=True,stock_uom="PCS")
