from unittest import TestCase
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

import frappe

from qcmc_logic.api import delivery_confirmation_service as logistics
from qcmc_logic.api import sales_order_scheduling_service as scheduling
from qcmc_logic.api import delivery_printing_service as printing


class SiteFreeSchedulingTestCase(TestCase):
	"""Provide framework services explicitly; these tests never connect to a site."""

	def setUp(self):
		db = MagicMock()
		db.sql.return_value = []
		db.exists.return_value = False
		db.table_exists.return_value = False
		def fail(message, exc=frappe.ValidationError, **kwargs):
			raise exc(message)
		for patcher in (
			patch.object(frappe, "db", db),
			patch.object(frappe, "session", frappe._dict(user="unit-test@example.com")),
			patch.object(frappe, "get_all", return_value=[]),
			patch.object(frappe, "get_system_settings", return_value="Banker's Rounding"),
			patch.object(frappe, "logger", return_value=MagicMock()),
			patch.object(frappe, "throw", side_effect=fail),
			patch.object(frappe, "msgprint"),
			patch.object(frappe.utils, "formatdate", side_effect=str),
			patch.object(scheduling, "_", side_effect=lambda value: value),
			patch.object(logistics, "_", side_effect=lambda value: value),
			patch.object(printing, "_", side_effect=lambda value: value),
		):
			patcher.start()
			self.addCleanup(patcher.stop)


class _CreateDeliveryNoteContext:
	def __init__(self, dn, available_qty):
		self.dn = dn
		self.available_qty = available_qty
		self.patches = []
		self.make_delivery_note = None

	def __enter__(self):
		self.patches = [
			patch.object(scheduling, "_validate_scheduling_role"),
			patch.object(
				scheduling,
				"_lock_sales_order_items",
				return_value=[frappe._dict(name=detail, parent="SO-1") for detail in self.available_qty],
			),
			patch.object(scheduling.frappe, "get_doc", return_value=frappe._dict(name="SO-1")),
			patch.object(scheduling, "_validate_sales_order", return_value=self.available_qty),
			patch("erpnext.selling.doctype.sales_order.sales_order.make_delivery_note", return_value=self.dn),
			patch("erpnext.stock.doctype.packed_item.packed_item.make_packing_list"),
		]
		started = [patcher.start() for patcher in self.patches]
		self.make_delivery_note = started[4]
		return self.make_delivery_note

	def __exit__(self, exc_type, exc_value, traceback):
		for patcher in reversed(self.patches):
			patcher.stop()


class TestSalesOrderDeliveryScheduling(SiteFreeSchedulingTestCase):
	def test_list_includes_regular_fob_and_fob_direct_types(self):
		with patch.object(scheduling, "_apply_sales_coordinator_scope"):
			scheduling.execute({"company": "Test Company", "delivery_date": "2026-12-07"})
		query = frappe.db.sql.call_args.args[0]
		self.assertIn("so.custom_so_type IN ('REGULAR', 'FOB', 'FOB-DIRECT')", query)

	def test_rejects_user_without_sales_coordinator_role(self):
		with (
			patch.object(scheduling.frappe, "session", frappe._dict(user="other@example.com")),
			patch.object(scheduling.frappe, "get_roles", return_value=["Sales User"]),
		):
			with self.assertRaises(frappe.PermissionError):
				scheduling._validate_scheduling_role()

	def test_allows_sales_coordinator_without_system_manager(self):
		with (
			patch.object(scheduling.frappe, "session", frappe._dict(user="coordinator@example.com")),
			patch.object(scheduling.frappe, "get_roles", return_value=["Sales Coordinator"]),
		):
			scheduling._validate_scheduling_role()

	def test_locks_selected_items_before_allocation(self):
		rows = [frappe._dict(name="SOI-1", parent="SO-1"), frappe._dict(name="SOI-2", parent="SO-1")]
		with patch.object(scheduling.frappe.db, "sql", return_value=rows) as sql:
			result = scheduling._lock_sales_order_items(["SOI-2", "SOI-1"])
		query, values = sql.call_args.args
		self.assertIn("FOR UPDATE", query)
		self.assertEqual(values, ("SOI-1", "SOI-2"))
		self.assertEqual(result, rows)

	def test_consolidates_matching_so_item_balances(self):
		rows = [
			frappe._dict(
				sales_order="SO-1", item_code="ITEM-1", warehouse="WH-1",
				so_detail="SOI-1", delivery_date="2026-09-10", available_from="2026-09-10",
				qty=50, delivered_qty=0, balance_qty=50, draft_dr_qty=0, available_qty=50,
			),
			frappe._dict(
				sales_order="SO-1", item_code="ITEM-1", warehouse="WH-1",
				so_detail="SOI-2", delivery_date="2026-09-11", available_from="2026-09-11",
				qty=50, delivered_qty=0, balance_qty=50, draft_dr_qty=0, available_qty=50,
			),
		]
		result = scheduling._consolidate_rows(rows)
		self.assertEqual(len(result), 1)
		self.assertEqual(result[0].available_qty, 100)
		self.assertEqual(result[0].so_details, ["SOI-1", "SOI-2"])
		self.assertEqual(result[0].delivery_dates, "2026-09-10, 2026-09-11")

	def test_full_quantity_report_created_dn_retains_sales_order_rates(self):
		item = frappe._dict(
			so_detail="SOI-1", qty=10, rate=200, price_list_rate=200, base_rate=200,
			amount=2000, base_amount=2000, discount_percentage=0, pricing_rules="",
		)
		dn = self._mapped_delivery_note([item])
		with self._create_delivery_note_context(dn, {"SOI-1": 10}):
			scheduling.create_delivery_notes(["SOI-1"])
		self.assertEqual(item.rate, 200)
		self.assertEqual(item.price_list_rate, 200)
		self.assertEqual(item.base_rate, 200)
		self.assertEqual(item.amount, 2000)
		self.assertEqual(item.base_amount, 2000)
		self.assertEqual(dn.net_total, 2000)
		self.assertEqual(dn.grand_total, 2000)
		self.assertEqual(dn.workflow_state, "Draft")
		dn.insert.assert_called_once_with()
		dn.db_set.assert_called_once_with("workflow_state", "For Stock Confirmation")

	def test_partial_quantity_report_created_dn_keeps_unit_rate_and_recalculates_amount(self):
		item = frappe._dict(
			so_detail="SOI-1", qty=10, rate=145, price_list_rate=150, base_rate=145,
			amount=1450, base_amount=1450, discount_percentage=3.333333, pricing_rules="PR-1",
		)
		dn = self._mapped_delivery_note([item])
		with self._create_delivery_note_context(dn, {"SOI-1": 4}):
			scheduling.create_delivery_notes(["SOI-1"])
		self.assertEqual(item.qty, 4)
		self.assertEqual(item.rate, 145)
		self.assertEqual(item.price_list_rate, 150)
		self.assertEqual(item.discount_percentage, 3.333333)
		self.assertEqual(item.pricing_rules, "PR-1")
		self.assertEqual(item.amount, 580)
		self.assertEqual(item.base_amount, 580)
		self.assertEqual(dn.net_total, 580)
		self.assertEqual(dn.grand_total, 580)
		dn.db_set.assert_called_once_with("workflow_state", "For Stock Confirmation")

	def test_requested_new_dr_quantity_is_applied_without_changing_so_schedule(self):
		item = frappe._dict(so_detail="SOI-1", qty=10, rate=100, base_rate=100, amount=1000, base_amount=1000)
		dn = self._mapped_delivery_note([item])
		with self._create_delivery_note_context(dn, {"SOI-1": 10}):
			scheduling.create_delivery_notes(["SOI-1"], requested_quantities='{"SOI-1": 4}')
		self.assertEqual(item.qty, 4)
		self.assertEqual(item.amount, 400)
		self.assertEqual(item.base_amount, 400)
		dn.insert.assert_called_once_with()

	def test_requested_new_dr_quantity_cannot_exceed_current_remaining_qty(self):
		item = frappe._dict(so_detail="SOI-1", qty=10, rate=100, base_rate=100, amount=1000, base_amount=1000)
		dn = self._mapped_delivery_note([item])
		with self._create_delivery_note_context(dn, {"SOI-1": 10}):
			with self.assertRaises(frappe.ValidationError):
				scheduling.create_delivery_notes(["SOI-1"], requested_quantities='{"SOI-1": 11}')
		dn.insert.assert_not_called()

	def test_selected_children_are_passed_to_standard_sales_order_mapper(self):
		item = frappe._dict(so_detail="SOI-2", qty=5, rate=200, base_rate=200, amount=1000, base_amount=1000)
		dn = self._mapped_delivery_note([item])
		with self._create_delivery_note_context(dn, {"SOI-2": 5}) as make_delivery_note:
			scheduling.create_delivery_notes(["SOI-2"])
		make_delivery_note.assert_called_once_with("SO-1", kwargs={"filtered_children": ["SOI-2"]})

	def _mapped_delivery_note(self, items):
		dn = MagicMock()
		dn.name = "DN-1"
		dn.items = items
		dn.get.return_value = dn.items

		def calculate_taxes_and_totals():
			for item in dn.items:
				item.amount = frappe.utils.flt(item.qty) * frappe.utils.flt(item.rate)
				item.base_amount = frappe.utils.flt(item.qty) * frappe.utils.flt(item.base_rate)
				item.net_amount = frappe.utils.flt(item.qty) * frappe.utils.flt(item.get("net_rate") or item.rate)
				item.base_net_amount = frappe.utils.flt(item.qty) * frappe.utils.flt(item.get("base_net_rate") or item.base_rate)
			dn.net_total = sum(item.amount for item in dn.items)
			dn.grand_total = dn.net_total
			dn.base_net_total = sum(item.base_amount for item in dn.items)
			dn.base_grand_total = dn.base_net_total

		dn.run_method.side_effect = lambda method: calculate_taxes_and_totals() if method == "calculate_taxes_and_totals" else None
		return dn

	def _create_delivery_note_context(self, dn, available_qty):
		return _CreateDeliveryNoteContext(dn, available_qty)


class TestDeliveryNoteStockConfirmation(SiteFreeSchedulingTestCase):
	def test_rejects_user_without_stock_confirm_role(self):
		with (
			patch.object(logistics.frappe, "session", frappe._dict(user="other@example.com")),
			patch.object(logistics.frappe, "get_roles", return_value=["Stock User"]),
		):
			with self.assertRaises(frappe.PermissionError):
				logistics._validate_logistics_role()

	def test_allows_stock_confirm_user_without_system_manager(self):
		with (
			patch.object(logistics.frappe, "session", frappe._dict(user="logistics@example.com")),
			patch.object(logistics.frappe, "get_roles", return_value=["Stock Confirm User"]),
		):
			logistics._validate_logistics_role()

	def test_logistics_saves_recommendations_without_changing_delivery_note(self):
		item = frappe._dict(name="DNI-1", item_code="ITEM-1", item_name="Item 1", qty=10, rate=2, base_rate=2)
		doc = MagicMock(items=[item])
		doc.name = "DN-1"
		doc.docstatus = 0
		doc.workflow_state = "For Stock Confirmation"
		with (
			patch.object(logistics.frappe, "get_doc", return_value=doc),
			patch.object(logistics, "_validate_delivery_note"),
			patch.object(logistics, "_validate_reason_code"),
			patch.object(logistics.frappe.db, "has_column", return_value=True),
		):
			logistics.save_logistics_remarks("DN-1", [{
				"dn_detail": "DNI-1",
				"logistics_reason": "SA",
				"logistics_remarks": "Partial stock",
				"logistics_proposed_qty": 6,
				"logistics_proposed_date": "2026-09-12",
			}])
		self.assertEqual(item.qty, 10)
		self.assertEqual(doc.workflow_state, "For Stock Confirmation")
		self.assertEqual(item.custom_logistics_reason, "SA")
		self.assertEqual(item.custom_logistics_proposed_qty, 6)
		self.assertEqual(item.custom_logistics_proposed_date, "2026-09-12")
		doc.save.assert_called_once_with(ignore_permissions=True)

	def test_logistics_bulk_saves_multiple_delivery_notes(self):
		item_1 = frappe._dict(name="DNI-1", parent="DN-1", item_code="ITEM-1", item_name="Item 1", qty=10)
		item_2 = frappe._dict(name="DNI-2", parent="DN-2", item_code="ITEM-2", item_name="Item 2", qty=20)
		doc_1 = MagicMock(items=[item_1])
		doc_1.name = "DN-1"
		doc_1.docstatus = 0
		doc_1.workflow_state = "For Stock Confirmation"
		doc_2 = MagicMock(items=[item_2])
		doc_2.name = "DN-2"
		doc_2.docstatus = 0
		doc_2.workflow_state = "For Stock Confirmation"
		with (
			patch.object(logistics.frappe, "get_doc", side_effect=[doc_1, doc_2]),
			patch.object(logistics, "_validate_delivery_note"),
			patch.object(logistics, "_validate_reason_code"),
			patch.object(logistics.frappe.db, "has_column", return_value=True),
		):
			logistics.save_logistics_remarks_bulk([
				{"delivery_note": "DN-1", "dn_detail": "DNI-1", "logistics_reason": "OK", "logistics_proposed_qty": 10},
				{"delivery_note": "DN-2", "dn_detail": "DNI-2", "logistics_reason": "SA", "logistics_proposed_qty": 12},
			])
		self.assertEqual(item_1.custom_logistics_reason, "OK")
		self.assertEqual(item_2.custom_logistics_reason, "SA")
		doc_1.save.assert_called_once_with(ignore_permissions=True)
		doc_2.save.assert_called_once_with(ignore_permissions=True)

	def test_confirmation_does_not_advance_delivery_note(self):
		doc = MagicMock()
		doc.workflow_state = "For Stock Confirmation"
		with (
			patch.object(logistics.frappe, "get_doc", return_value=doc),
			patch.object(logistics, "_validate_delivery_note"),
		):
			logistics.confirm_delivery_notes(["DN-1"], "Available")
		self.assertEqual(doc.workflow_state, "For Stock Confirmation")
		doc.save.assert_not_called()

	def test_logistics_reason_options_start_blank_not_to(self):
		with patch.object(logistics.frappe.db, "table_exists", return_value=False):
			options = logistics.get_logistics_reason_options()["options"]
		self.assertTrue(options.startswith("\nOK"))
		self.assertFalse(options.startswith("TO"))


class TestDeliveryNotePrinting(SiteFreeSchedulingTestCase):
	def test_rejects_user_without_invoicing_clerk_role(self):
		with (
			patch.object(printing.frappe, "session", frappe._dict(user="other@example.com")),
			patch.object(printing.frappe, "get_roles", return_value=["Stock User"]),
		):
			with self.assertRaises(frappe.PermissionError):
				printing._validate_invoicing_role()

	def test_assigns_unique_dr_number_with_write_permission(self):
		doc = MagicMock()
		doc.name = "DN-1"
		doc.company = "QC Styropackaging Corporation"
		with (
			patch.object(printing, "_validate_invoicing_role"),
			patch.object(printing, "_get_locked_delivery_note", return_value=doc),
			patch.object(printing, "_validate_delivery_note"),
			patch.object(printing.frappe, "db", MagicMock(get_value=MagicMock(side_effect=[None, "DR-100"]))),
			patch.object(printing, "_get_print_format", return_value="Configured Default"),
			patch.object(printing.frappe, "cache", MagicMock()),
			patch.object(printing, "_", side_effect=lambda value: value),
		):
			result = printing.assign_dr_number("DN-1", "DR-100")
		self.assertEqual(doc.custom_dr_number, "DR-100")
		doc.check_permission.assert_called_once_with("write")
		doc.save.assert_called_once_with()
		self.assertEqual(result["print_format"], "Configured Default")

	def test_duplicate_dr_number_is_rejected_before_saving(self):
		doc = MagicMock()
		doc.name = "DN-2"
		doc.company = "QC Styropackaging Corporation"
		doc.docstatus = 0
		doc.workflow_state = "For DR Printing"
		with (
			patch.object(printing, "_validate_invoicing_role"),
			patch.object(printing, "_get_locked_delivery_note", return_value=doc),
			patch.object(printing, "_validate_delivery_note"),
			patch.object(printing.frappe, "db", MagicMock(get_value=MagicMock(return_value="DN-1"))),
			patch.object(printing.frappe, "cache", MagicMock()),
			patch.object(printing, "_", side_effect=lambda value: value),
			patch.object(printing.frappe, "throw", side_effect=lambda message, exc=frappe.ValidationError, **kwargs: (_ for _ in ()).throw(exc(message))),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "already assigned"):
				printing.assign_dr_number("DN-2", "DR-100")
		doc.save.assert_not_called()

	def test_submit_requires_dr_number(self):
		doc = MagicMock()
		doc.name = "DN-1"
		doc.custom_dr_number = ""
		with (
			patch.object(printing, "_validate_invoicing_role"),
			patch.object(printing, "_get_locked_delivery_note", return_value=doc),
			patch.object(printing, "_validate_delivery_note"),
		):
			with self.assertRaises(frappe.ValidationError):
				printing.submit_for_delivery(["DN-1"])

	def test_submit_uses_controlled_workflow_transition(self):
		doc = MagicMock()
		doc.name = "DN-1"
		doc.custom_dr_number = "DR-100"
		doc.as_json.return_value = '{"doctype":"Delivery Note","name":"DN-1"}'
		released = MagicMock(docstatus=0, workflow_state="To Deliver and Bill")
		with (
			patch.object(printing, "_validate_invoicing_role"),
			patch.object(printing, "_get_locked_delivery_note", return_value=doc),
			patch.object(printing, "_validate_delivery_note"),
			patch.object(printing, "_is_v2_printing_draft", return_value=True),
			patch("frappe.model.workflow.apply_workflow", return_value=released) as apply_workflow,
		):
			printing.submit_for_delivery(["DN-1"])
		apply_workflow.assert_called_once_with(doc.as_json.return_value, "Submit for Delivery")
		doc.save.assert_not_called()
		doc.db_set.assert_not_called()
		self.assertEqual(released.docstatus, 0)
		self.assertEqual(released.workflow_state, "To Deliver and Bill")

	def test_legacy_printing_transition_keeps_compatibility_path(self):
		doc = MagicMock()
		doc.name = "LEGACY-DN"
		doc.custom_dr_number = "DR-LEGACY"
		with (
			patch.object(printing, "_validate_invoicing_role"),
			patch.object(printing, "_get_locked_delivery_note", return_value=doc),
			patch.object(printing, "_validate_delivery_note"),
			patch.object(printing, "_is_v2_printing_draft", return_value=False),
		):
			printing.submit_for_delivery(["LEGACY-DN"])
		self.assertEqual(doc.workflow_state, "To Deliver and Bill")
		self.assertEqual(doc.status, "To Deliver and Bill")
		doc.check_permission.assert_called_once_with("write")
		doc.save.assert_called_once_with()

	def test_v2_release_requires_finalized_qty_and_logistics_scope(self):
		item = frappe._dict(name="DNI-1", custom_so_delivery_schedule="SCHED-1", qty=10,
			warehouse="FG - Guyong", precision=lambda field: 0)
		doc = SimpleNamespace(name="DN-V2", docstatus=0, workflow_state="To Deliver and Bill",
			custom_dr_number="DR-100", items=[item], get=lambda field: getattr(doc, field, None))
		schedule = frappe._dict(final_qty=10, confirmation_status="Finalized",
			sales_confirmed_by="sales@example.com", logistics_confirmed_by="logistics@example.com")
		with (
			patch.object(printing.frappe, "get_roles", return_value=["Invoicing Clerk"]),
			patch.object(printing, "_is_v2_printing_draft", return_value=True),
			patch.object(printing.frappe.db, "get_value", return_value=schedule),
			patch.object(printing, "_validate_warehouse_access") as warehouse_scope,
		):
			printing._validate_v2_release_transition(doc)
		warehouse_scope.assert_called_once_with("FG - Guyong", require_transact=True)
		self.assertEqual(doc.workflow_state, "To Deliver and Bill")

	def test_v2_release_rejects_quantity_different_from_final_schedule(self):
		item = frappe._dict(name="DNI-1", custom_so_delivery_schedule="SCHED-1", qty=9,
			warehouse="FG - Guyong", precision=lambda field: 0)
		doc = SimpleNamespace(name="DN-V2", docstatus=0, workflow_state="To Deliver and Bill",
			custom_dr_number="DR-100", items=[item], get=lambda field: getattr(doc, field, None))
		schedule = frappe._dict(final_qty=10, confirmation_status="Finalized",
			sales_confirmed_by="sales@example.com", logistics_confirmed_by="logistics@example.com")
		with (
			patch.object(printing.frappe, "get_roles", return_value=["Invoicing Clerk"]),
			patch.object(printing, "_is_v2_printing_draft", return_value=True),
			patch.object(printing.frappe.db, "get_value", return_value=schedule),
			patch.object(printing, "_validate_warehouse_access"),
		):
			with self.assertRaisesRegex(frappe.ValidationError, "must match its jointly finalized schedule"):
				printing._validate_v2_release_transition(doc)

	def test_proceed_ignores_unsaved_quantity_instructions_and_changes_workflow_only(self):
		item = frappe._dict(
			custom_logistics_reason="OK",
			name="DNI-1", item_code="ITEM-1", item_name="Item 1", qty=10, rate=2, base_rate=2,
			net_rate=2, base_net_rate=2, conversion_factor=1, so_detail="SOI-1",
			against_sales_order="SO-1", warehouse="WH-1",
		)
		doc = MagicMock(items=[item])
		doc.name = "DN-1"
		doc.docstatus = 0
		doc.workflow_state = "For Stock Confirmation"
		source = frappe._dict(name="SOI-1", parent="SO-1", qty=10, delivered_qty=0)
		with (
			patch.object(logistics, "_validate_sales_approval_role"),
			patch.object(logistics, "_get_locked_delivery_note", return_value=doc),
			patch.object(logistics, "_validate_warehouse_access"),
			patch.object(frappe, "get_doc", return_value=source),
			patch.object(scheduling, "_get_draft_delivery_note_qty", return_value=10),
		):
			logistics.proceed_to_dr_printing("DN-1", [{
				"dn_detail": "DNI-1",
				"approved_qty": 6,
				"approved_date": "2026-09-12",
			}])
		self.assertEqual(item.qty, 10, "workflow progression never applies a submitted quantity proposal")
		self.assertIsNone(item.get("amount"), "workflow progression does not recalculate or rewrite commercial amounts")
		self.assertEqual(doc.workflow_state, "For DR Printing")
		doc.save.assert_called_once_with()

	def test_v2_proceed_uses_schedule_date_when_dn_item_has_no_delivery_date_field(self):
		item = frappe._dict(
			name="DNI-1", item_code="ITEM-1", so_detail="SOI-1", against_sales_order="SO-1",
			warehouse="WH-1", custom_so_delivery_schedule="SCHED-1",
		)
		linked = frappe._dict(
			sales_order="SO-1", sales_order_item="SOI-1", item_code="ITEM-1",
			warehouse="WH-1", delivery_date="2026-11-12",
		)
		self.assertTrue(logistics._validate_v2_delivery_schedule_link(item, linked, "2026-11-12"))
		with self.assertRaises(frappe.ValidationError):
			logistics._validate_v2_delivery_schedule_link(item, linked, "2026-11-13")
		with self.assertRaises(frappe.ValidationError):
			logistics._validate_v2_delivery_schedule_link(item, linked, None)

	def test_sales_rejection_leaves_original_delivery_note_quantity(self):
		item = frappe._dict(
			custom_logistics_reason="OK",
			name="DNI-1", item_code="ITEM-1", item_name="Item 1", qty=10, rate=2, base_rate=2,
			net_rate=2, base_net_rate=2, conversion_factor=1, so_detail="SOI-1",
			against_sales_order="SO-1", warehouse="WH-1",
		)
		doc = MagicMock(items=[item])
		doc.name = "DN-1"
		doc.docstatus = 0
		doc.workflow_state = "For Stock Confirmation"
		source = frappe._dict(name="SOI-1", parent="SO-1", qty=10, delivered_qty=0)
		with (
			patch.object(logistics, "_validate_sales_approval_role"),
			patch.object(logistics, "_get_locked_delivery_note", return_value=doc),
			patch.object(logistics, "_validate_warehouse_access"),
			patch.object(frappe, "get_doc", return_value=source),
			patch.object(scheduling, "_get_draft_delivery_note_qty", return_value=10),
		):
			logistics.proceed_to_dr_printing("DN-1", [{"dn_detail": "DNI-1", "approved_qty": 10}])
		self.assertEqual(item.qty, 10)
		self.assertEqual(doc.workflow_state, "For DR Printing")
		doc.save.assert_called_once_with()

	def test_release_rejects_partial_document_selection(self):
		doc = MagicMock(items=[frappe._dict(name="A"), frappe._dict(name="B")])
		with patch.object(logistics, "_get_locked_delivery_note", return_value=doc), patch.object(logistics, "_validate_sales_review_delivery_note"):
			with self.assertRaises(frappe.ValidationError):
				logistics._approve_delivery_note_for_dr("DN", {"A": {"approved_qty": 1}})
		doc.save.assert_not_called()

	def test_release_requires_logistics_confirmation(self):
		with self.assertRaises(frappe.ValidationError):
			logistics._validate_sales_decision_for_reason(frappe._dict(item_code="ITEM"), {})

	def test_status_only_progression_requires_persisted_logistics_commitment(self):
		with self.assertRaises(frappe.ValidationError):
			logistics._validate_saved_logistics_commitment(frappe._dict(
				item_code="ITEM", custom_logistics_reason="SA", custom_logistics_proposed_qty=None))
		with self.assertRaises(frappe.ValidationError):
			logistics._validate_saved_logistics_commitment(frappe._dict(
				item_code="ITEM", custom_logistics_reason="OR", custom_logistics_proposed_date=None))
		logistics._validate_saved_logistics_commitment(frappe._dict(
			item_code="ITEM", custom_logistics_reason="OK", custom_logistics_proposed_qty=None))

	def test_stock_availability_allows_zero_with_sales_reschedule(self):
		item = frappe._dict(item_code="EFB12", custom_logistics_reason="SA", custom_logistics_proposed_qty=0)
		with self.assertRaises(frappe.ValidationError):
			logistics._validate_sales_decision_for_reason(item, {"approved_qty": 0, "remove_item": 1})
		logistics._validate_sales_decision_for_reason(item, {
			"approved_qty": 0,
			"approved_date": "2026-10-20",
			"remove_item": 1,
		})

	def test_workbench_autosave_rejects_stale_document(self):
		from qcmc_logic.qcmc_logics.page.delivery_schedule_workbench import delivery_schedule_workbench as workbench
		doc = MagicMock(modified="new-version")
		with patch.object(logistics, "_get_locked_delivery_note", return_value=doc):
			with self.assertRaises(frappe.ValidationError):
				workbench.autosave_item({"delivery_note": "DN", "dn_detail": "A", "document_modified": "old-version"})
		doc.save.assert_not_called()

	def test_release_rejects_stale_workbench_review(self):
		doc = MagicMock(items=[frappe._dict(name="A")], modified="new-version")
		with patch.object(logistics, "_get_locked_delivery_note", return_value=doc), patch.object(logistics, "_validate_sales_review_delivery_note"):
			with self.assertRaises(frappe.ValidationError):
				logistics._approve_delivery_note_for_dr("DN", {"A": {"document_modified": "old-version"}})
		doc.save.assert_not_called()

	def test_sales_approval_cannot_exceed_logistics_committed_quantity(self):
		item = frappe._dict(
			name="DNI-1", item_code="ITEM-1", item_name="Item 1", qty=10, rate=2, base_rate=2,
			net_rate=2, base_net_rate=2, conversion_factor=1, so_detail="SOI-1",
			against_sales_order="SO-1", warehouse="WH-1",
			custom_logistics_reason="SA", custom_logistics_proposed_qty=6,
		)
		doc = MagicMock(items=[item])
		doc.name = "DN-1"
		doc.docstatus = 0
		doc.workflow_state = "For Stock Confirmation"
		with (
			patch.object(logistics, "_validate_sales_approval_role"),
			patch.object(logistics, "_get_locked_delivery_note", return_value=doc),
			patch.object(logistics, "_validate_warehouse_access"),
		):
			with self.assertRaises(frappe.ValidationError):
				logistics.proceed_to_dr_printing("DN-1", [{
					"dn_detail": "DNI-1",
					"approved_qty": 7,
					"approved_date": "2026-09-12",
				}])
