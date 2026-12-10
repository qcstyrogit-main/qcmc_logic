import base64
import hashlib
import os
import binascii
import frappe
from frappe.utils import getdate
from frappe.utils.file_manager import save_file
from .parser import parse_advice


@frappe.whitelist()
def import_html(company, posting_date, filename, content):
    """Create a private, non-posting remittance batch."""
    frappe.has_permission("Remittance Import", "create", throw=True)
    frappe.get_doc("Company", company).check_permission("read")
    if not posting_date:
        frappe.throw("Select a posting date.")
    posting_date = getdate(posting_date)
    filename = os.path.basename(filename.replace(chr(92), "/"))
    if not filename.lower().endswith((".html", ".htm")):
        frappe.throw("Select an HTML payment advice.")
    if len(content) > 7_000_000:
        frappe.throw("HTML file exceeds 5 MB.")
    try:
        raw = base64.b64decode(content, validate=True)
        if not raw or len(raw) > 5_000_000:
            raise ValueError("HTML file must be between 1 byte and 5 MB.")
        parsed = parse_advice(raw.decode("utf-8-sig"))
    except (ValueError, KeyError, UnicodeError, binascii.Error) as exc:
        frappe.throw("Cannot parse payment advice: " + str(exc))
    digest = hashlib.sha256(raw).hexdigest()
    duplicate = frappe.db.exists("Remittance Import", {"source_hash": digest})
    if duplicate or frappe.db.exists("Remittance Import", {"company": company, "remittance_reference": parsed["remittance_reference"]}):
        frappe.throw("This remittance has already been imported.")
    doc = frappe.new_doc("Remittance Import")
    doc.update({k:v for k,v in parsed.items() if k not in ("posting_period", "payee")})
    doc.update(dict(company=company, posting_date=posting_date, currency="PHP",
                    naming_series="RMI-.YYYY.-.#####", source_file_name=filename,
                    source_hash=digest, status="Needs Review",
                    parse_message="HTML totals reconciled. Invoice matching and accounting posting are not enabled. Source WHT signs preserved. Posting period: " + parsed["posting_period"] + "; Payee: " + parsed["payee"]))
    attachment = save_file(filename, raw, None, None, is_private=1)
    doc.source_file = attachment.file_url
    doc.insert()
    # Frappe may update the File when the Attach field is saved.
    # Reload before changing attachment metadata to avoid a stale timestamp.
    attachment.reload()
    attachment.attached_to_doctype = doc.doctype
    attachment.attached_to_name = doc.name
    attachment.attached_to_field = "source_file"
    attachment.save()
    return {"name": doc.name, "reference": doc.remittance_reference, "line_count": len(doc.lines),
            "net_amount": doc.net_amount}
