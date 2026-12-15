from unittest import TestCase
from unittest.mock import patch
import frappe

from qcmc_logic import physical_count_movement_guard_v2 as guard
from qcmc_logic.physical_count_scope_v2 import CountScope, Mode, Selector
from qcmc_logic import physical_count_reservation_v2 as registry


class TestPhysicalCountMovementGuardV2(TestCase):
    def doc(self, kind, **fields):
        return frappe._dict(doctype=kind, **fields)

    def test_stock_entry_checks_both_legs_without_guessing_location(self):
        doc = self.doc("Stock Entry", items=[{"item_code":"I", "s_warehouse":"A",
                        "t_warehouse":"B", "location":"accounting", "to_location":"other"}])
        self.assertEqual(guard.document_touches(doc,"before_submit"),
                         {("A","I",None),("B","I",None)})

    def test_location_transfer_exact_both_ends(self):
        doc = self.doc("Location Transfer", warehouse="WH", item_code="I",
                       source_location="A", target_location="B")
        self.assertEqual(guard.document_touches(doc,"before_cancel"),
                         {("WH","I","A"),("WH","I","B")})

    def test_allocation_verified_vs_suggested(self):
        doc = self.doc("Storage Allocation", warehouse="WH", locations=[
            {"item_code":"A","status":"VERIFIED","actual_location":"L1"},
            {"item_code":"B","status":"PENDING_VERIFICATION","suggested_location":"L2"}])
        self.assertEqual(guard.document_touches(doc,"before_submit"),
                         {("WH","A","L1"),("WH","B",None)})

    def test_warehouse_transfer_events(self):
        doc = self.doc("Warehouse Transfer",source_warehouse="A",target_warehouse="B",
                       transfer_items=[{"item_code":"I"}],transfer_status="Received")
        self.assertEqual(guard.document_touches(doc,"before_submit"),{("A","I",None)})
        for event in ("before_cancel","before_update_after_submit"):
            self.assertEqual(guard.document_touches(doc,event),{("A","I",None),("B","I",None)})

    def test_nonstock_invoice_ignored(self):
        for kind in ("Sales Invoice","Purchase Invoice"):
            doc=self.doc(kind,update_stock=0,items=[{"warehouse":"WH","item_code":"I"}])
            self.assertEqual(guard.document_touches(doc,"before_submit"),set())
            doc.update_stock=1
            self.assertEqual(guard.document_touches(doc,"before_submit"),{("WH","I",None)})

    def test_delivery_packed_items(self):
        doc=self.doc("Delivery Note",items=[{"warehouse":"WH","item_code":"KIT"}],
                     packed_items=[{"warehouse":"WH","item_code":"COMPONENT"}])
        self.assertIn(("WH","COMPONENT",None),guard.document_touches(doc,"before_submit"))

    def test_purchase_receipt_rejected_warehouse(self):
        doc=self.doc("Purchase Receipt",items=[{"warehouse":"WH","rejected_warehouse":"REJ","item_code":"I"}])
        self.assertIn(("REJ","I",None),guard.document_touches(doc,"before_submit"))

    def test_reconciliation_details_even_without_main_items(self):
        doc=self.doc("Stock Reconciliation",custom_physical_count=1,set_warehouse="WH",
                     custom_physical_count_results=[{"item_code":"I","location":"A"}])
        self.assertIn(("WH","I",None),guard.document_touches(doc,"before_submit"))

    def test_disabled_flag_no_queries(self):
        with patch.object(registry,"_enabled",return_value=False), patch.object(guard,"check_touches") as check:
            guard.guard_document(self.doc("Stock Entry"),"before_submit")
            check.assert_not_called()

    def test_sorted_mutexes_and_conflicts(self):
        scope=CountScope("A",Mode.PARTIAL,(Selector("I","L1"),))
        row=frappe._dict(reconciliation="RECO")
        with patch.object(registry,"_lock_warehouse") as lock, patch.object(registry,"_active_rows",side_effect=lambda w:[row] if w=="A" else []), patch.object(registry,"_read_scope",return_value=scope):
            self.assertEqual(guard.check_touches({("B","I",None),("A","I",None)}),[{"warehouse":"A","reconciliation":"RECO"}])
            self.assertEqual([c.args[0] for c in lock.call_args_list],["A","B"])
            self.assertEqual(guard.check_touches({("A","I","L2")}),[])

    def test_hooks_preserve_existing_handlers(self):
        hooks={"Stock Entry":{"before_submit":"old"}}
        guard.register_hooks(hooks)
        guard.register_hooks(hooks)
        self.assertEqual(hooks["Stock Entry"]["before_submit"],[guard.HOOK,"old"])
        for kind, events in guard.EVENTS.items():
            for event in events:
                self.assertIn(guard.HOOK,hooks[kind][event])
