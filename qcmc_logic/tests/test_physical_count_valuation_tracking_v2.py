from unittest import TestCase
from qcmc_logic.physical_count_fifo_v2 import queue_state,estimate
from qcmc_logic.physical_count_tracked_identity_v2 import aggregate

class TestValuationTrackingV2(TestCase):
    def test_fifo_layers_and_shortage(self):
        state=queue_state("[[5,10],[5,20]]",10,150)
        self.assertEqual(estimate(state,-6),-70)
        self.assertEqual(estimate(state,0),0)
        self.assertEqual(estimate(state,2,25),50)
        with self.assertRaisesRegex(ValueError,"explicit"):
            estimate(state,2)
    def test_fifo_invalid_evidence(self):
        for raw,book,value in [("[[5,10]]",10,50),("[[5,10]]",5,51),("[[-5,10]]",-5,-50),("not-json",1,1)]:
            with self.assertRaises(ValueError): queue_state(raw,book,value)
    def test_batch_identity_distinct_and_unassigned(self):
        rows=[{"ledger":"1","actual_qty":5,"location":"A","entries":[{"batch":"B1","qty":5}]},
              {"ledger":"2","actual_qty":4,"location":None,"entries":[{"batch":"B2","qty":4}]}]
        state=aggregate(rows,9,batch_required=True,serial_required=False)
        self.assertEqual(state["unassigned_signed_qty"],4)
        self.assertFalse(state["location_identity_verified"])
    def test_serial_duplicate_rejected(self):
        rows=[{"ledger":"1","actual_qty":2,"location":"A","entries":[{"serial":"S1","qty":1},{"serial":"S1","qty":1}]}]
        with self.assertRaisesRegex(ValueError,"Duplicate"): aggregate(rows,2,batch_required=False,serial_required=True)
    def test_serial_qty_and_direction_and_missing(self):
        for entries in ([{"serial":"S1","qty":2}],[{"serial":"S1","qty":-1}],[]):
            with self.assertRaises(ValueError):
                aggregate([{"ledger":"1","actual_qty":1,"entries":entries}],1,batch_required=False,serial_required=True)
    def test_serial_double_ownership_rejected(self):
        rows=[{"ledger":str(i),"actual_qty":1,"location":l,"entries":[{"serial":"S1","qty":1}]} for i,l in enumerate(["A","B"])]
        with self.assertRaisesRegex(ValueError,"ownership"): aggregate(rows,2,batch_required=False,serial_required=True)
    def test_batch_plus_serial_requires_both(self):
        rows=[{"ledger":"1","actual_qty":1,"entries":[{"serial":"S1","qty":1}]}]
        with self.assertRaisesRegex(ValueError,"identity"): aggregate(rows,1,batch_required=True,serial_required=True)
