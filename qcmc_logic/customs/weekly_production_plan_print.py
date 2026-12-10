from collections import defaultdict

import frappe
from frappe.utils import getdate


def get_weekly_production_plan_print_rows(doc):
	"""Return every machine/date slot, with its FG rows or one empty placeholder."""
	item_codes = {
		row.product_code
		for table_field in ("item_1_schedule", "item_2_schedule")
		for row in (doc.get(table_field) or [])
		if row.product_code
	}
	material_types = _get_item_material_types(item_codes)
	items_by_slot = defaultdict(list)
	for row in doc.get("item_1_schedule") or []:
		items_by_slot[_slot_key(row.machine, row.plan_date)].append(
			_production_row(row, material_types.get(row.product_code, ""))
		)
	for row in doc.get("item_2_schedule") or []:
		items_by_slot[_slot_key(row.machine, row.plan_date)].append(
			_secondary_row(row, material_types.get(row.product_code, ""))
		)

	result = []
	seen_slots = set()
	for slot in doc.get("machine_schedule") or []:
		key = _slot_key(slot.machine, slot.plan_date)
		if key in seen_slots:
			continue
		seen_slots.add(key)
		result.extend(items_by_slot.pop(key, None) or [_placeholder_row(slot)])

	# Keep manually entered rows visible even if their slot was later removed.
	for key in sorted(items_by_slot):
		result.extend(items_by_slot[key])
	return result


def _get_item_material_types(item_codes):
	if not item_codes:
		return {}
	return {
		row.name: _material_code_from_inventory_type(row.custom_inventory_type_)
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", sorted(item_codes)]},
			fields=["name", "custom_inventory_type_"],
		)
	}


def _material_code_from_inventory_type(inventory_type):
	"""Reduce Item inventory types such as PETPT45 to their print-summary group."""
	value = (inventory_type or "").strip().upper()
	for material_code in ("EPS", "EPP", "EPE", "EPO", "PET", "PSP", "PP", "PS"):
		if value.startswith(material_code):
			return material_code
	return value


def _slot_key(machine, plan_date):
	return machine or "", getdate(plan_date).isoformat() if plan_date else ""


def _base_row(row, *, material_tag="", is_secondary=False, is_placeholder=False):
	return frappe._dict(
		machine=row.machine,
		plan_date=row.plan_date,
		product_code="" if is_placeholder else row.get("product_code", ""),
		product_description="" if is_placeholder else row.get("product_description", ""),
		cavs=None if is_placeholder else row.get("cavs"),
		paid_hrs=None if is_secondary or is_placeholder else row.get("paid_hrs"),
		vos=None if is_secondary or is_placeholder else row.get("vos"),
		cm_co=None if is_secondary or is_placeholder else row.get("cm_co"),
		stab=None if is_secondary or is_placeholder else row.get("stab"),
		plan_hrs=None if is_secondary or is_placeholder else row.get("plan_hrs"),
		std_weight_gm=None if is_placeholder else row.get("std_weight_gm"),
		cycle_time=None if is_placeholder else row.get("cycle_time"),
		f_rate=None if is_secondary or is_placeholder else row.get("f_rate"),
		soph=None if is_placeholder else row.get("soph"),
		daily_volume_qty=None if is_placeholder else row.get("daily_volume_qty"),
		daily_volume_kgs=None if is_placeholder else row.get("daily_volume_kgs"),
		remarks="" if is_secondary or is_placeholder else row.get("remarks", ""),
		mat_type="" if is_placeholder else material_tag,
		is_secondary=is_secondary,
		is_placeholder=is_placeholder,
	)


def _production_row(row, material_tag=""):
	return _base_row(row, material_tag=material_tag)


def _secondary_row(row, material_tag=""):
	result = _base_row(row, material_tag=material_tag, is_secondary=True)
	result.f_rate = row.get("factor_rate")
	return result


def _placeholder_row(slot):
	return _base_row(slot, is_placeholder=True)
