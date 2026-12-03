import frappe


PRINT_FORMAT = "Weekly Production Plan Schedule"
DOCTYPE = "Weekly Production Plan"
TEMPLATE = "{% include 'qcmc_logic/templates/print_formats/weekly_production_plan.html' %}"


def execute():
	if frappe.db.exists("Print Format", PRINT_FORMAT):
		print_format = frappe.get_doc("Print Format", PRINT_FORMAT)
	else:
		print_format = frappe.new_doc("Print Format")
		print_format.name = PRINT_FORMAT

	print_format.update(
		{
			"doc_type": DOCTYPE,
			"module": "QCMC Logics",
			"standard": "No",
			"custom_format": 1,
			"disabled": 0,
			"print_format_type": "Jinja",
			"html": TEMPLATE,
			"pdf_generator": "wkhtmltopdf",
			"margin_top": 0,
			"margin_bottom": 0,
			"margin_left": 0,
			"margin_right": 0,
			"font_size": 7,
			"page_number": "Bottom Center",
		}
	)
	print_format.save(ignore_permissions=True)
	frappe.db.set_value("DocType", DOCTYPE, "default_print_format", PRINT_FORMAT)
	frappe.clear_cache(doctype=DOCTYPE)
