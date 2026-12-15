from unittest import TestCase
from uuid import uuid4
from qcmc_logic.physical_count_tracked_capture_v2 import capture_baseline,replay,verify_baseline

class TestTrackedCaptureV2(TestCase):
    def setUp(self):
        self.base=capture_baseline("ITEM","WH",{"location_identity_verified":True,"posting_authorized":False,
            "evidence_sha256":"a"*64,"warehouse_qty":2,"identity_balances":[
                {"batch":"","serial":"S1","location":"A","quantity":1},
                {"batch":"","serial":"S2","location":"A","quantity":1}]},batch_required=False,serial_required=True,stock_uom="PCS")
    def event(self,serial="S1",loc="A",q="1",prev="0",action="ADD",reason=""):
        return {"event_id":str(uuid4()),"baseline_sha256":self.base["sha256"],"item":"ITEM","warehouse":"WH",
            "location":loc,"batch":"","serial":serial,"uom":"PCS","quantity":q,"expected_previous":prev,"action":action,"reason":reason}
    def run_events(self,*events):return replay(self.base,events,active_locations={"A","B"})
    def test_missing_is_not_zero(self):
        self.assertEqual(self.run_events()["missing_count"],2)
        r=self.run_events(self.event(q="0",action="RECOUNT",reason="Not found"))
        self.assertEqual(r["missing_count"],1)
        self.assertEqual(r["details"][0]["variance"],"-1")
        self.assertIsNone(r["details"][1]["actual"])
    def test_exact_retry(self):
        e=self.event()
        r=self.run_events(e,e)
        self.assertTrue(r["outcomes"][1]["replayed"])
        self.assertEqual(r["details"][0]["actual"],"1")
    def test_modified_retry_rejected(self):
        e=self.event()
        with self.assertRaisesRegex(ValueError,"UUID reused"):self.run_events(e,{**e,"location":"B"})
    def test_duplicate_serial_same_or_other_location(self):
        with self.assertRaisesRegex(ValueError,"resulting"):self.run_events(self.event(),self.event(prev="1"))
        with self.assertRaisesRegex(ValueError,"another location"):self.run_events(self.event(),self.event(loc="B"))
    def test_corrected_location_keeps_explicit_zero(self):
        r=self.run_events(self.event(),self.event(q="1",prev="1",action="DEDUCT"),self.event(loc="B"))
        self.assertEqual([(x["location"],x["actual"]) for x in r["details"] if x["serial"]=="S1"],[("A","0"),("B","1")])
    def test_unknown_identity_and_invalid_uom(self):
        for e in (self.event(serial="S9"),self.event(loc="C"),self.event(q="2"),{**self.event(),"uom":"BOX"}):
            with self.assertRaises(ValueError):self.run_events(e)
    def test_stale_baseline_and_tampering(self):
        with self.assertRaisesRegex(ValueError,"baseline changed"):self.run_events({**self.event(),"baseline_sha256":"b"*64})
        self.base["payload"]["rows"][0]["quantity"]="2"
        with self.assertRaisesRegex(ValueError,"checksum"):verify_baseline(self.base)
    def test_batch_independent_identity_quantities(self):
        self.base=capture_baseline("ITEM","WH",{"location_identity_verified":True,"posting_authorized":False,
            "evidence_sha256":"b"*64,"warehouse_qty":5,"identity_balances":[
                {"batch":"B1","serial":"","location":"A","quantity":3},{"batch":"B2","serial":"","location":"A","quantity":2}]},
            batch_required=True,serial_required=False,stock_uom="PCS")
        e={**self.event(serial="",q="2"),"batch":"B1"}
        r=self.run_events(e)
        self.assertEqual(r["details"][0]["variance"],"-1")
        self.assertIsNone(r["details"][1]["actual"])
