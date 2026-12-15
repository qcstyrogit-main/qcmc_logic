from unittest import TestCase
from qcmc_logic.physical_count_fifo_adjustment_v2 import adjustment,verify
from qcmc_logic.physical_count_fifo_v2 import queue_state

class TestFIFOAdjustmentV2(TestCase):
    def setUp(self): self.state=queue_state([[5,10],[5,20]],10,150)
    def test_shortage_crosses_layers(self):
        p=adjustment(self.state,-6)
        self.assertEqual(p["after"]["layers"],[(4,20)])
        self.assertEqual(p["value_delta"],-70)
        self.assertTrue(verify(p,queue_state([[4,20]],4,80),-70))
    def test_receipt_explicit_rate(self):
        p=adjustment(self.state,3,receipt_rate=30,reason="Reviewed synthetic cost")
        self.assertEqual(p["after"]["layers"],[(5,10),(5,20),(3,30)])
        self.assertEqual(p["value_delta"],90)
    def test_excess_requires_rate_and_reason(self):
        for kwargs in ({},{"receipt_rate":30},{"reason":"Reviewed"},{"receipt_rate":0,"reason":"Reviewed"}):
            with self.assertRaises(ValueError): adjustment(self.state,3,**kwargs)
    def test_wrong_layer_order_and_collapsed_queue_rejected(self):
        p=adjustment(self.state,0)
        for layers in ([[5,20],[5,10]],[[10,15]]):
            with self.assertRaisesRegex(ValueError,"cost layers"):
                verify(p,queue_state(layers,10,150),0)
    def test_adjacent_equal_rates_can_merge(self):
        p=adjustment(self.state,3,receipt_rate=20,reason="Reviewed")
        self.assertTrue(verify(p,queue_state([[5,10],[5,20],[3,20]],13,210),60))
    def test_wrong_ledger_delta_rejected(self):
        p=adjustment(self.state,-6)
        with self.assertRaisesRegex(ValueError,"ledger value"):
            verify(p,p["after"],-90)
    def test_overissue_rejected(self):
        with self.assertRaises(ValueError): adjustment(self.state,-11)
