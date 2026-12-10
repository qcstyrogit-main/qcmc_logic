from unittest import TestCase
from unittest.mock import patch

import frappe

from qcmc_logic.customs.weekly_production_plan_print import get_weekly_production_plan_print_rows


class PrintableRow(frappe._dict):
	__getattr__ = frappe._dict.__getattr__


class TestWeeklyProductionPlanPrint(TestCase):
	def setUp(self):
		self.item_query = patch(
			"qcmc_logic.customs.weekly_production_plan_print.frappe.get_all",
			return_value=[],
		)
		self.get_items = self.item_query.start()
		self.addCleanup(self.item_query.stop)

	def test_every_machine_date_slot_is_printed(self):
		doc = frappe._dict(
			machine_schedule=[
				PrintableRow(machine="AVM1", plan_date="2026-10-05"),
				PrintableRow(machine="AVM1", plan_date="2026-10-06"),
				PrintableRow(machine="AVM2", plan_date="2026-10-05"),
			],
			item_1_schedule=[
				PrintableRow(machine="AVM1", plan_date="2026-10-05", product_code="ITEM-1"),
			],
			item_2_schedule=[],
		)

		rows = get_weekly_production_plan_print_rows(doc)

		self.assertEqual(len(rows), 3)
		self.assertEqual(rows[0].product_code, "ITEM-1")
		self.assertTrue(rows[1].is_placeholder)
		self.assertEqual((rows[2].machine, rows[2].plan_date), ("AVM2", "2026-10-05"))

	def test_multiple_products_and_fg2_are_kept_in_the_same_slot(self):
		doc = frappe._dict(
			machine_schedule=[PrintableRow(machine="AVM1", plan_date="2026-10-05")],
			item_1_schedule=[
				PrintableRow(machine="AVM1", plan_date="2026-10-05", product_code="FG1-A"),
				PrintableRow(machine="AVM1", plan_date="2026-10-05", product_code="FG1-B"),
			],
			item_2_schedule=[
				PrintableRow(machine="AVM1", plan_date="2026-10-05", product_code="FG2-A"),
			],
		)

		rows = get_weekly_production_plan_print_rows(doc)

		self.assertEqual([row.product_code for row in rows], ["FG1-A", "FG1-B", "FG2-A"])
		self.assertTrue(rows[-1].is_secondary)

	def test_material_types_come_from_items_for_fg1_and_fg2(self):
		doc = frappe._dict(
			machine_schedule=[PrintableRow(machine="AVM1", plan_date="2026-10-05")],
			item_1_schedule=[
				PrintableRow(
					machine="AVM1", plan_date="2026-10-05", product_code="FG1-A", mat_type="OLD"
				),
			],
			item_2_schedule=[
				PrintableRow(machine="AVM1", plan_date="2026-10-05", product_code="FG2-A"),
			],
		)
		self.get_items.return_value = [
			frappe._dict(name="FG1-A", custom_inventory_type_=" petpt45 "),
			frappe._dict(name="FG2-A", custom_inventory_type_="psp-box"),
		]
		rows = get_weekly_production_plan_print_rows(doc)

		self.assertEqual([row.mat_type for row in rows], ["PET", "PSP"])
