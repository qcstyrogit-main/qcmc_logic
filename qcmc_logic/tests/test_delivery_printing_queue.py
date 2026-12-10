"""Site-free checks for Delivery Note Printing queue candidate selection."""

from unittest import TestCase
from unittest.mock import Mock, patch
from types import SimpleNamespace

import frappe

from qcmc_logic.api import delivery_printing_service as printing


class TestPrintingQueue(TestCase):
	def test_filters_candidates_before_loading_documents(self):
		get_list = Mock(return_value=[])
		with patch.object(printing, "_validate_invoicing_role"), \
			patch.object(printing, "_", side_effect=lambda value: value), \
			patch.object(frappe, "get_list", get_list), \
			patch.object(frappe, "get_doc") as get_doc:
			result = printing.get_workbench_data({
				"company": "QC", "delivery_date": "2026-12-10", "warehouse": "Main"
			})
		self.assertEqual(result["rows"], [])
		self.assertEqual(get_list.call_args.kwargs["filters"], {
			"company": "QC", "docstatus": 0, "workflow_state": "Draft",
			"posting_date": ["<=", "2026-12-10"],
		})
		get_doc.assert_not_called()

	def test_invoice_lookup_is_batched_for_visible_notes(self):
		docs = {}
		for name in ("DN-1", "DN-2"):
			item = SimpleNamespace(name=name + "-ITEM", item_code="ITEM", item_name="Item",
				qty=1, warehouse="Main", get=lambda key: {"against_sales_order": "SO-1"}.get(key))
			docs[name] = SimpleNamespace(name=name, items=[item], posting_date="2026-12-10",
				customer_name="Customer", modified="now",
				get=lambda key: {"custom_dr_number": "", "custom_sales_order": "SO-1"}.get(key))
		invoice_rows = [frappe._dict(delivery_note="DN-1", name="SI-1", docstatus=0)]
		with patch.object(printing, "_validate_invoicing_role"), \
			patch.object(printing, "_is_printable_queue_document", return_value=True), \
			patch.object(printing, "_validate_warehouse_access"), \
			patch.object(printing, "_", side_effect=lambda value: value), \
			patch.object(frappe, "get_list", return_value=[frappe._dict(name=name) for name in docs]), \
			patch.object(frappe, "get_doc", side_effect=lambda _dt, name: docs[name]), \
			patch.object(frappe, "has_permission", return_value=True), \
			patch.object(frappe, "db", frappe._dict(sql=Mock(return_value=invoice_rows))) as db:
			result = printing.get_workbench_data({"company": "QC", "delivery_date": "2026-12-10"})
		self.assertEqual(db.sql.call_count, 1)
		self.assertEqual(db.sql.call_args.args[1]["delivery_notes"], ("DN-1", "DN-2"))
		self.assertEqual([len(row["invoices"]) for row in result["rows"]], [1, 0])
