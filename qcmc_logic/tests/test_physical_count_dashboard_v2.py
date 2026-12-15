from unittest import TestCase
from io import BytesIO
from openpyxl import load_workbook
from qcmc_logic.api.physical_count_dashboard_v2 import progress,make_workbook
from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector

class TestDashboardV2(TestCase):
    def setUp(self):
        self.scope=CountScope("WH",Mode.PARTIAL,(Selector(item="I"),Selector(item="J")))
        self.snapshot={"items":{"I":{"locations":{"A":"5","B":"0"}},
                                "J":{"locations":{"A":"10"}}}}

    def test_pair_coverage_includes_explicit_zero_not_missing(self):
        p=progress(self.scope,self.snapshot,{("I","A"):0},{("I","A"):0})
        self.assertEqual((p["expected_pairs"],p["counted_pairs"],p["uncounted_pairs"]),(3,1,2))
        self.assertEqual(p["coverage_percent"],33.33)
        self.assertEqual(p["locations"][0]["status"],"Partial")

    def test_additional_count_does_not_inflate_coverage(self):
        p=progress(self.scope,self.snapshot,{("I","C"):5},{("I","C"):5,("OTHER","A"):1})
        self.assertEqual(p["coverage_percent"],0)
        self.assertEqual(p["additional_pairs"],1)
        self.assertEqual(p["out_of_scope_pairs"],1)

    def test_missing_baseline_unknown_coverage(self):
        p=progress(self.scope,None,{("I","C"):0},{("I","C"):0})
        self.assertIsNone(p["coverage_percent"])
        self.assertIsNone(p["expected_pairs"])

    def test_explicit_selector_without_prior_balance(self):
        scope=CountScope("WH",Mode.PARTIAL,(Selector("I","C"),))
        p=progress(scope,self.snapshot,{}, {})
        self.assertEqual(p["expected_pairs"],1)
        self.assertEqual(p["uncounted_pairs"],1)

    def test_export_filters_and_formula_like_text(self):
        p=progress(CountScope("WH",Mode.PARTIAL,(Selector(item="=1+2"),)),
                   {"items":{"=1+2":{"locations":{"A":"0","B":"1"}}}},
                   {("=1+2","A"):0},{("=1+2","A"):0})
        data={"progress":p,"scanner":{"reported_pending":0,"sessions":[]},
              "event_sources":{"Manual":1},"financial_visible":False}
        book=load_workbook(BytesIO(make_workbook(data,status="Counted")))
        self.assertEqual(book.sheetnames,["Summary","Count Progress","Scanner Sessions"])
        self.assertEqual(book["Count Progress"].max_row,2)
        cell=book["Count Progress"]["A2"]
        self.assertEqual(cell.value,"=1+2")
        self.assertEqual(cell.data_type,"s")
        with self.assertRaises(ValueError):
            make_workbook(data,status="invalid")
