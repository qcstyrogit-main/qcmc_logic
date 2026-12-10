"""Isolated printing checks; no site connection or database writes."""
from copy import deepcopy
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from jinja2 import Environment

import frappe

from qcmc_logic.api import delivery_printing_service as printing
from qcmc_logic.patches.print_delivery_note_manufacturing_detail_rows import NEW_ROWS
from qcmc_logic.patches import migrate_delivery_note_manufacturing_details as migration


class TestPrintingPreview(TestCase):
	def test_legacy_manufacturing_values_are_copied_before_field_removal(self):
		legacy = frappe._dict(name="DNI-1", parent="DN-1", idx=1, item_code="ITEM-1",
			custom_manufacture_date="2026-12-09", custom_lot_number="LOT-1",
			custom_quantity=4, docstatus=0)
		order = []
		child = MagicMock()
		child.db_insert.side_effect = lambda: order.append("copied")
		with patch.object(migration.frappe, "db", MagicMock(
			has_column=MagicMock(return_value=True), sql=MagicMock(return_value=[legacy]),
			get_value=MagicMock(return_value=None), exists=MagicMock(return_value=False))), \
			patch.object(migration.frappe, "get_doc", return_value=child) as get_doc, \
			patch.object(migration.frappe, "clear_cache"), \
			patch.object(migration, "delete_custom_fields", side_effect=lambda *args: order.append("removed")):
			migration.execute()
		self.assertEqual(order, ["copied", "removed"])
		self.assertEqual(get_doc.call_args.args[0]["delivery_note_item"], "DNI-1")
		self.assertEqual(get_doc.call_args.args[0]["lot_no"], "LOT-1")

	def test_prints_lot_first_and_only_rows_with_lot_or_jo(self):
		item = SimpleNamespace(name="DNI-1", custom_lot_number=None)
		details = [
			SimpleNamespace(delivery_note_item="DNI-1", lot_no="LOT-1", jo_no="JO-1", mfg_date=None, qty=2),
			SimpleNamespace(delivery_note_item="DNI-1", lot_no="", jo_no="JO-2", mfg_date=None, qty=3),
			SimpleNamespace(delivery_note_item="DNI-1", lot_no="", jo_no="", mfg_date=None, qty=4),
		]
		html = Environment().from_string(NEW_ROWS).render(doc=SimpleNamespace(
			items=[item], custom_manufacturing_details=details))
		self.assertIn("LOT-1", html)
		self.assertIn("JO-2", html)
		self.assertNotIn("JO-1", html)
		self.assertNotIn(">4<", html)

	def test_manufacturing_details_save_only_on_current_printable_draft(self):
		item = frappe._dict(name="DNI-1", item_code="ITEM-1")
		doc = MagicMock()
		doc.name, doc.modified, doc.items = "DN-1", "current", [item]
		details = [{"name": "DNI-1", "manufacturing_details": [
			{"mfg_date": "2026-12-09", "lot_no": "LOT-1", "jo_no": "JO-1", "qty": "4"},
			{"mfg_date": "2026-12-10", "lot_no": "", "jo_no": "JO-2", "qty": "2"},
		]}]
		with (patch.object(printing, "_get_locked_delivery_note", return_value=doc),
			patch.object(printing, "_validate_delivery_note"),
			patch.object(printing, "_is_v2_printing_draft", return_value=True)):
			with self.assertRaises(ValueError):
				printing.save_manufacturing_details("DN-1", "stale", details)
			doc.save.assert_not_called()
			result = printing.save_manufacturing_details("DN-1", "current", details)
		self.assertEqual(result["delivery_note"], "DN-1")
		doc.set.assert_called_once_with("custom_manufacturing_details", [])
		self.assertEqual(doc.append.call_count, 2)
		self.assertEqual(doc.append.call_args_list[0].args[1]["lot_no"], "LOT-1")
		self.assertEqual(doc.append.call_args_list[1].args[1]["jo_no"], "JO-2")
		doc.save.assert_called_once_with(ignore_permissions=True)

	def setUp(self):
		self.dn = MagicMock(name="Delivery Note")
		self.dn.name = "DN-test"
		self.dn.get.side_effect = {"custom_dr_number": "DR-test"}.get
		self.dn.items = [frappe._dict(name="DNI-test", item_code="A", qty=100, uom="Nos", conversion_factor=1)]
		self.invoice = MagicMock()
		self.invoice.name = "SI-test"
		self.invoice.docstatus = 0
		self.invoice.custom_invoice_number = "INV-test"
		self.invoice.custom_delivery_number = "DR-test"
		self.invoice.get.side_effect = lambda key: getattr(self.invoice, key)
		self.invoice.items = [frappe._dict(dn_detail="DNI-test", delivery_note="DN-test", item_code="A", qty=100, uom="Nos", conversion_factor=1)]
		for patcher in (
			patch.object(printing, "_validate_invoicing_role"),
			patch.object(printing, "_", side_effect=lambda value: value),
			patch.object(printing.frappe, "get_meta", return_value=frappe._dict(default_print_format="Standard")),
			patch.object(printing.frappe, "get_doc", side_effect=lambda doctype, name: self.dn if doctype == "Delivery Note" else self.invoice),
			patch.object(printing.frappe, "throw", side_effect=ValueError),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def verify(self):
		return printing.verify_sales_invoice_for_preview("DN-test", "INV-test", "SI-test")

	def test_matching_invoice_passes(self):
		self.assertTrue(self.verify()["verified"])
		self.invoice.check_permission.assert_any_call("read")
		self.invoice.check_permission.assert_any_call("print")

	def test_mismatched_quantity_fails(self):
		self.invoice.items[0].qty = 1
		with self.assertRaises(ValueError):
			self.verify()

	def test_extra_or_duplicate_item_fails(self):
		for detail in ("DNI-test", "unrelated"):
			with self.subTest(detail=detail):
				self.invoice.items = self.invoice.items[:1] + [deepcopy(self.invoice.items[0])]
				self.invoice.items[1].dn_detail = detail
				with self.assertRaises(ValueError):
					self.verify()

	def test_missing_item_fails(self):
		self.invoice.items = []
		with self.assertRaises(ValueError):
			self.verify()

	def test_wrong_delivery_note_fails(self):
		self.invoice.items[0].delivery_note = "Other-DN"
		with self.assertRaises(ValueError):
			self.verify()

	def test_submitted_invoice_fails(self):
		self.invoice.docstatus = 1
		with self.assertRaises(ValueError):
			self.verify()

	def test_preview_by_name_uses_saved_number(self):
		self.assertTrue(printing.verify_sales_invoice_for_preview("DN-test", sales_invoice="SI-test")["verified"])

	def test_default_print_format(self):
		with patch.object(printing.frappe, "get_meta", return_value=frappe._dict(default_print_format="Configured Default")):
			self.assertEqual(printing._get_print_format("QC Styropackaging Corporation"), "Configured Default")

	def test_creation_retry_verifies_existing_invoice(self):
		mapper = MagicMock()
		with (
			patch.object(printing.frappe, "db", MagicMock(get_value=MagicMock(return_value="SI-test"))),
			patch.object(printing.frappe, "cache", MagicMock()),
			patch.object(printing.frappe, "has_permission", return_value=True),
			patch.object(printing.frappe, "get_meta", return_value=MagicMock(get_field=MagicMock(return_value=frappe._dict(length=10)))),
			patch.dict(sys.modules, {"qcmc_logic.api.delivery_note": MagicMock(create_sales_invoice_from_draft_dn=mapper)}),
		):
			result = printing.create_sales_invoices('["DN-test"]', "INV-test")
			self.assertTrue(result["verified"])
			mapper.assert_not_called()

	def test_create_invoice_saves_gr_number_before_preview(self):
		invoice = MagicMock()
		invoice.name = "SI-new"
		invoice.get.return_value = None
		invoice.company = "QC Styropackaging Corporation"
		with (
			patch.object(printing, "_get_locked_delivery_note", return_value=self.dn),
			patch.object(printing, "_validate_delivery_note"),
			patch.object(printing.frappe, "db", MagicMock(get_value=MagicMock(return_value=None), sql=MagicMock(return_value=[]))),
			patch.object(printing.frappe, "cache", MagicMock()),
			patch.object(printing.frappe, "has_permission", return_value=True),
			patch.object(printing.frappe, "get_meta", return_value=MagicMock(get_field=MagicMock(return_value=frappe._dict(length=10)))),
			patch.dict(sys.modules, {"qcmc_logic.api.delivery_note": MagicMock(create_sales_invoice_from_draft_dn=MagicMock(return_value=invoice))}),
		):
			result = printing.create_sales_invoices('["DN-test"]', "INV-new", "5018294406")
		self.assertEqual(invoice.custom_gr_number, "5018294406")
		invoice.insert.assert_called_once_with()
		self.assertEqual(result["sales_invoice"], "SI-new")

	def test_duplicate_invoice_number_cannot_be_reused_for_another_delivery_note(self):
		mapper = MagicMock()
		with (
			patch.object(printing.frappe, "db", MagicMock(get_value=MagicMock(return_value="SI-OTHER-DN"))),
			patch.object(printing.frappe, "cache", MagicMock()),
			patch.object(printing.frappe, "has_permission", return_value=True),
			patch.object(printing.frappe, "get_meta", return_value=MagicMock(get_field=MagicMock(return_value=frappe._dict(length=10)))),
			patch.object(printing, "verify_sales_invoice_for_preview", side_effect=frappe.ValidationError("invoice belongs to another DN")) as verify,
			patch.dict(sys.modules, {"qcmc_logic.api.delivery_note": MagicMock(create_sales_invoice_from_draft_dn=mapper)}),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "another DN"):
				printing.create_sales_invoices('["DN-2"]', "INV-10")
		verify.assert_called_once_with("DN-2", "INV-10", "SI-OTHER-DN")
		mapper.assert_not_called()

	def test_v2_printing_draft_uses_fields_present_on_sales_order_schema(self):
		doc = SimpleNamespace(name="DN-v2", docstatus=0, workflow_state="Draft",
			custom_sales_order="SO-v2", company="Company", customer="Customer", get=lambda field: {
				"custom_sales_order": "SO-v2"}.get(field), items=[
				frappe._dict(against_sales_order="SO-v2", so_detail="SOI-v2",
					custom_so_delivery_schedule="SCHED-v2", item_code="ITEM", warehouse="WH")])
		def get_value(doctype, name, fields=None, **kwargs):
			if doctype == "Sales Order" and name == "SO-v2" and fields == ["company", "customer", "docstatus", "status"]:
				return frappe._dict(company="Company", customer="Customer", docstatus=1, status="To Deliver and Bill")
			if doctype == "SO Delivery Schedule":
				return frappe._dict(sales_order="SO-v2", sales_order_item="SOI-v2",
					item_code="ITEM", warehouse="WH", confirmation_status="Finalized", endorsement_status="Endorsed",
					history_status="Verified", sales_confirmed_by="sales", logistics_confirmed_by="logistics")
			if doctype == "Sales Order" and fields == "custom_delivery_schedule_v2_enabled":
				return 1
			return None
		with patch.object(printing.frappe, "db", MagicMock(get_value=MagicMock(side_effect=get_value))):
			self.assertTrue(printing._is_v2_printing_draft(doc))
