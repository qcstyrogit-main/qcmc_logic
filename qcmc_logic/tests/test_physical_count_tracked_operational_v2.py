from unittest import TestCase
from copy import deepcopy
from qcmc_logic.physical_count_tracked_operational_v2 import freeze_history,verify_history,locations

class TestTrackedOperational(TestCase):
    def setUp(self):
        self.e={"facts":[{"ledger":"S1","posting_datetime":"2026-01-01 10:00:00","actual_qty":3}],
            "allocations":[{"name":"A1","completed_at":"2026-01-01 10:01:00","actual_qty":3}],
            "transfers":[],"uom":"PCS","flags":{"batch_required":True,"serial_required":False}}
        self.f=freeze_history(self.e)
    def test_unchanged_history(self):
        self.assertEqual(verify_history(self.f,freeze_history(self.e)),0)
    def test_later_movement_and_backdate(self):
        e=deepcopy(self.e);e["transfers"].append({"name":"L1","transferred_at":"2026-01-01 10:03:00"})
        self.assertEqual(verify_history(self.f,freeze_history(e),"2026-01-01 10:02:00"),1)
        with self.assertRaisesRegex(ValueError,"Backdated"):
            verify_history(self.f,freeze_history(e),"2026-01-01 10:04:00")
    def test_mutated_or_deleted_history(self):
        for e in (deepcopy(self.e),deepcopy(self.e)):
            if e["facts"]:e["facts"][0]["actual_qty"]=4
            with self.assertRaisesRegex(ValueError,"history changed"):verify_history(self.f,freeze_history(e))
        e=deepcopy(self.e);e["allocations"]=[]
        with self.assertRaisesRegex(ValueError,"history changed"):verify_history(self.f,freeze_history(e))
    def test_removed_cancellation_and_uom(self):
        e=deepcopy(self.e);e["audited_cancelled_allocations"]=["C1"]
        with self.assertRaisesRegex(ValueError,"evidence disappeared"):verify_history(freeze_history(e),self.f)
        e=deepcopy(self.e);e["uom"]="BOX"
        with self.assertRaisesRegex(ValueError,"identity changed"):verify_history(self.f,freeze_history(e))
    def test_batch_and_serial_location_filters(self):
        s={"batch_required":True,"serial_required":True,"identity_balances":[
            {"batch":"B1","serial":"S1","location":"A","quantity":1},
            {"batch":"B2","serial":"S2","location":"A","quantity":1},
            {"batch":"B1","serial":"S3","location":"B","quantity":1}]}
        self.assertEqual(locations(s,"B1"),{"A":1,"B":1})
        self.assertEqual(locations(s,"B1","S2"),{})
        self.assertEqual(locations(s,serial="S2"),{"A":1})
