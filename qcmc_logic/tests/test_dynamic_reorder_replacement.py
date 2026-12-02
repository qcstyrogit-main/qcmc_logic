"""Unit checks for safe supersession scope and quantity accounting."""
from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import MagicMock, patch
import frappe
from qcmc_logic import dynamic_reorder_replacement as r


class TestReplacement(TestCase):
    def setUp(self):
        self.h=frappe._dict(name="NEW",company="MC",mapping="MAP",warehouse="P",
            details='{"warehouses":["P"]}')
        self.mr=frappe._dict(name="OLD",company="MC",docstatus=1,status="Partially Received",
            material_request_type="Material Transfer",custom_replenishment_mapping="MAP",
            custom_replenishment_history="OLD-H",transaction_date=date(2026,11,26),
            items=[frappe._dict(item_code="I",warehouse="P",stock_qty=100,ordered_qty=40)])
        # frappe._dict attribute "items" is a dict method; use a document-like mock.
        self.doc=MagicMock()
        for k,v in self.mr.items():
            setattr(self.doc,k,v)
        self.doc.get.side_effect=lambda k,*a:self.mr.get(k,*a)
        self.prior=frappe._dict(company="MC",mapping="MAP",warehouse="P",item_code="I")

    def plan(self, automatic=True, regional=True, active=False):
        with patch.object(r,"business_date",return_value=date(2026,12,3)),patch.object(frappe,"get_doc",return_value=self.doc),patch.object(frappe,"db",MagicMock()) as db,patch.object(r,"downstream_active",return_value=active):
            db.get_value.return_value=self.prior
            return r.replacement_plan(self.h,"I","Transfer",["OLD"],automatic=automatic,regional=regional)

    def test_partial_older_generated_request_replaceable(self):
        self.assertEqual(self.plan(),([self.doc],[]))

    def test_manual_or_draft_request_protected(self):
        self.mr.custom_replenishment_history=None
        self.assertEqual(self.plan(),([],["OLD"]))
        self.mr.custom_replenishment_history="OLD-H"
        self.doc.docstatus=0
        self.assertEqual(self.plan(),([],["OLD"]))

    def test_same_day_and_active_work_protected(self):
        self.assertEqual(self.plan(active=True),([],["OLD"]))
        self.doc.transaction_date=date(2026,12,3)
        self.assertEqual(self.plan(),([],["OLD"]))

    def test_generic_scheduler_does_not_churn_same_approval(self):
        self.doc.custom_replenishment_history=self.h.name
        self.assertEqual(self.plan(automatic=True,regional=False),([],["OLD"]))

    def test_wrong_mapping_or_multi_item_protected(self):
        self.mr.custom_replenishment_mapping="OTHER"
        self.assertEqual(self.plan(),([],["OLD"]))
        self.mr.custom_replenishment_mapping="MAP"
        self.doc.items=self.doc.items*2
        self.assertEqual(self.plan(),([],["OLD"]))

    def test_stale_indented_corrected_and_unrelated_supply_retained(self):
        with patch.object(frappe,"db",MagicMock()) as db:
            db.sql.side_effect=[[frappe._dict(projected_qty=140,indented_qty=100)],
                [frappe._dict(name="OLD",material_request_type="Material Transfer",stock_qty=100,ordered_qty=40),
                 frappe._dict(name="OTHER",material_request_type="Purchase",stock_qty=20,ordered_qty=0)]]
            self.assertEqual(r.projected_without_superseded(self.h,"I",[self.doc]),Decimal(60))
            self.assertTrue(all("FOR UPDATE" in call.args[0] for call in db.sql.call_args_list))
