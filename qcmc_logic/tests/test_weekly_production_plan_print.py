from unittest import TestCase

import frappe

from qcmc_logic.customs.weekly_production_plan_print import get_weekly_production_plan_print_rows


class PrintableRow(frappe._dict):
	__getattr__ = frappe._dict.__getattr__


class TestWeeklyProductionPlanPrint(TestCase):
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
