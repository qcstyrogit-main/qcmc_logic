from unittest import TestCase
from uuid import uuid4
from decimal import Decimal
from qcmc_logic.physical_count_transactions_v2 import (
    CountIdentity, normalize_event, apply_event, apply_batch, corrected_count,
)
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector


class TestCountTransactionsV2(TestCase):
    def setUp(self):
        self.scope=CountScope("WH",Mode.PARTIAL,(Selector(item="I"),))
        self.identity=CountIdentity("I","WH","A",tag="TAG1")

    def event(self, action="ADD", qty="2", expected="0", **kwargs):
        raw={"event_id":str(uuid4()),"action":action,"source":"Scanner",
             "uom":"PCS","quantity":qty,"expected_previous":expected,**kwargs}
        return normalize_event(raw,stock_uom="PCS",factors={"PCS":1,"BOX":12},whole_stock=True)

    def test_add_deduct_recount(self):
        a=self.event(qty=5)
        d=self.event("DEDUCT",2,5,source="Manual")
        r=self.event("RECOUNT",0,3,source="Excel",reason="Verified empty")
        balances,history,outcomes=apply_batch([(self.identity,e) for e in (a,d,r)],{}, {},self.scope)
        self.assertEqual(balances[self.identity],0)
        self.assertEqual([Decimal(o["delta"]) for o in outcomes],[5,-2,-3])
        self.assertEqual(len(history),3)

    def test_package_capture_exact_and_audited(self):
        e=self.event(qty="2.5",uom="BOX",package_capture={
            "raw_barcode":"I;1;BOX;WO-1","pack_count":"2","loose_quantity":"0.5"})
        self.assertEqual(e["stock_qty"],"30.0")
        self.assertEqual(e["package_capture"]["pack_count"],"2")
        self.assertEqual(e["package_capture"]["raw_barcode"],"I;1;BOX;WO-1")

    def test_package_capture_mismatch_rejected(self):
        for capture in (
            {"raw_barcode":"I;2;BOX","pack_count":"2","loose_quantity":"0"},
            {"raw_barcode":"I;1;PCS","pack_count":"2","loose_quantity":"0"},
            {"raw_barcode":"I;2;BOX","pack_count":"1.5","loose_quantity":"0"},
        ):
            with self.assertRaises(ValueError):
                self.event(qty="2",uom="BOX",package_capture=capture)

    def test_conversion(self):
        e=self.event(qty="2.5",uom="BOX")
        self.assertEqual(Decimal(e["stock_qty"]),30)
        self.assertEqual(e["input_qty"],"2.5")
        self.assertEqual(e["conversion_factor"],"12")

    def test_fractional_stock_blocked(self):
        with self.assertRaisesRegex(ValueError,"whole"):
            self.event(qty="0.1",uom="BOX")

    def test_unconfigured_uom(self):
        with self.assertRaisesRegex(ValueError,"Unconfigured"):
            self.event(uom="PACK")

    def test_invalid_quantity(self):
        for q in ("NaN","Infinity",-1,0,None,True):
            with self.subTest(q=q),self.assertRaises(ValueError):
                self.event(qty=q)

    def test_recount_requires_reason(self):
        with self.assertRaisesRegex(ValueError,"reason"):
            self.event("RECOUNT",0)

    def test_retry_no_double_count(self):
        e=self.event()
        b,h,_=apply_batch([(self.identity,e)],{}, {},self.scope)
        b2,h2,results=apply_batch([(self.identity,e)],b,h,self.scope)
        self.assertEqual(b,b2)
        self.assertEqual(h,h2)
        self.assertTrue(results[0]["replayed"])

    def test_changed_event_rejected(self):
        e=self.event()
        b,h,_=apply_batch([(self.identity,e)],{}, {},self.scope)
        with self.assertRaisesRegex(ValueError,"reused"):
            apply_batch([(self.identity,{**e,"stock_qty":"3"})],b,h,self.scope)

    def test_stale_expected_previous_rejected(self):
        with self.assertRaisesRegex(ValueError,"changed"):
            apply_event(5,self.event())

    def test_negative_running_balance(self):
        with self.assertRaisesRegex(ValueError,"negative"):
            apply_event(0,self.event("DEDUCT",1))

    def test_tag_conflict_across_locations(self):
        b,h,_=apply_batch([(self.identity,self.event())],{}, {},self.scope)
        other=CountIdentity("I","WH","B",tag="tag1")
        with self.assertRaisesRegex(ValueError,"already assigned"):
            apply_batch([(other,self.event())],b,h,self.scope)

    def test_tagged_untagged_mix_rejected(self):
        b,h,_=apply_batch([(self.identity,self.event())],{}, {},self.scope)
        with self.assertRaisesRegex(ValueError,"cannot be mixed"):
            apply_batch([(CountIdentity("I","WH","A"),self.event())],b,h,self.scope)

    def test_outside_scope_and_batch_atomicity(self):
        b,h={},{}
        with self.assertRaisesRegex(ValueError,"outside"):
            apply_batch([(self.identity,self.event()),(CountIdentity("J","WH","A"),self.event())],b,h,self.scope)
        self.assertEqual((b,h),({},{}))

    def test_zero_correction_distinguished_from_blank(self):
        for zero in ("0","0.000000000",0):
            self.assertEqual(corrected_count(10,zero,"Verified zero"),0)
        for blank in (None,"","   "):
            self.assertEqual(corrected_count(10,blank),10)
        with self.assertRaisesRegex(ValueError,"reason"):
            corrected_count(10,0)
