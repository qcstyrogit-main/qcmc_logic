from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
    create_custom_fields({
        "Payment Entry": [
            dict(fieldname="custom_collection_receipt", label="Collection Receipt",
                 fieldtype="Link", options="Collection Receipt", insert_after="custom_ref_doc",
                 read_only=1, no_copy=1, search_index=1),
            dict(fieldname="custom_collection_instrument_key", label="Collection Instrument ID",
                 fieldtype="Data", insert_after="custom_collection_receipt",
                 read_only=1, no_copy=1),
        ]
    })
