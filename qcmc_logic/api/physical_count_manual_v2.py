"""Authenticated Desk-only V2 counting and XLSX import endpoints.

No guest access, no client-supplied conversion factors or source labels.
Feature flag and active reservation required; only Draft is supported.
"""
import base64
import binascii
from io import BytesIO
from uuid import UUID, uuid5, NAMESPACE_URL
from zipfile import ZipFile, BadZipFile
import hashlib

import frappe
from qcmc_logic import physical_count_session_v2 as sessions
from qcmc_logic import physical_count_event_journal_v2 as journal
from qcmc_logic import physical_count_reservation_v2 as registry

HEADERS=("Item","Storage Location","UOM","Quantity","Expected Previous Count","Action","Reason","Inventory Tag")
MAX_BYTES=2*1024*1024


def _context(reconciliation):
    sessions._actor("Stock User")
    registry._require_enabled()
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("write")
    return sessions._context(reconciliation,doc.set_warehouse)


def _entry(warehouse, row, source, event_id):
    return {"identity":{"item":row.get("item"),"warehouse":warehouse,
                        "location":row.get("location"),"tag":row.get("tag") or ""},
            "event":{"event_id":str(UUID(str(event_id))),"source":source,
                     "action":row.get("action"),"quantity":row.get("quantity"),
                     "expected_previous":row.get("expected_previous"),
                     "uom":row.get("uom"),"reason":row.get("reason") or ""}}


def parse_workbook(encoded, reconciliation, warehouse):
    from openpyxl import load_workbook
    if not isinstance(encoded,str) or len(encoded)>MAX_BYTES*2:
        raise ValueError("Workbook is too large")
    try:
        raw=base64.b64decode(encoded,validate=True)
    except (ValueError,binascii.Error) as exc:
        raise ValueError("Invalid workbook encoding") from exc
    if len(raw)>MAX_BYTES:
        raise ValueError("Workbook is too large")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            members=archive.infolist()
            if len(members)>100 or sum(x.file_size for x in members)>16*1024*1024:
                raise ValueError("Workbook expands beyond allowed size")
            if any("vbaProject" in x.filename or "externalLinks/" in x.filename for x in members):
                raise ValueError("Macros and external links are not permitted")
            from xml.etree import ElementTree
            from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
            for member in members:
                if not member.filename.lower().endswith((".xml",".rels")):
                    continue
                xml=archive.read(member).decode("utf-8-sig")
                if chr(0) in xml or "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
                    raise ValueError("DTD and entity declarations are not allowed")
                if member.filename.startswith("xl/worksheets/") and member.filename.endswith(".xml"):
                    root=ElementTree.fromstring(xml)
                    for cell in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c"):
                        column,row=coordinate_from_string(cell.attrib["r"])
                        if column_index_from_string(column)>8 or row>501:
                            raise ValueError("Maximum 500 rows and eight columns")
        book=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    except BadZipFile as exc:
        raise ValueError("A valid .xlsx workbook is required") from exc
    try:
        if book.sheetnames!=["Physical Count"]:
            raise ValueError("Use the single-sheet Physical Count template")
        sheet=book.active
        if (sheet.max_row or 0)>501 or (sheet.max_column or 0)>8:
            raise ValueError("Maximum 500 rows and eight columns")
        # Reject hidden/extra columns even if workbook dimensions were forged.
        sheet.reset_dimensions()
        rows=sheet.iter_rows(max_col=9)
        header=next(rows,None)
        if not header or tuple(c.value for c in header[:8])!=HEADERS or header[8].value is not None:
            raise ValueError("Workbook headers do not match template")
        entries=[]; numbers=[]; errors=[]
        digest=hashlib.sha256(raw).hexdigest()
        for number,cells in enumerate(rows,2):
            if number>501:
                raise ValueError("Maximum 500 data rows")
            if not any(c.value is not None for c in cells):
                continue
            try:
                if cells[8].value is not None or any(c.data_type=="f" for c in cells):
                    raise ValueError("Formulas and extra columns are not allowed")
                item,loc,uom,qty,previous,action,reason,tag=(c.value for c in cells[:8])
                if any(not isinstance(v,str) or not v.strip() for v in (item,loc,uom)):
                    raise ValueError("Item, location and UOM must be text")
                if tag is not None and not isinstance(tag,str):
                    raise ValueError("Inventory tag must be text")
                eid=uuid5(NAMESPACE_URL,f"pcv2:{reconciliation}:{digest}:{number}")
                entries.append(_entry(warehouse,{"item":item,"location":loc,"uom":uom,
                    "quantity":qty,"expected_previous":0 if previous is None else previous,
                    "action":action or "RECOUNT","reason":reason or "Physical count import",
                    "tag":tag},"Excel",eid))
                numbers.append(number)
            except (ValueError,TypeError) as exc:
                errors.append({"row":number,"message":str(exc)})
        if not entries and not errors:
            raise ValueError("Workbook has no count rows")
        return entries,numbers,errors
    finally:
        book.close()


@frappe.whitelist()
def availability(reconciliation):
    if not registry._enabled():
        return {"available":False}
    doc=frappe.get_doc("Stock Reconciliation",reconciliation)
    doc.check_permission("read")
    if doc.docstatus!=0 or doc.workflow_state!="Draft" or "Stock User" not in frappe.get_roles():
        return {"available":False}
    return {"available":bool(frappe.db.exists(registry.DOCTYPE,{"reconciliation":reconciliation,
        "reservation_state":"Active"})) and bool(frappe.has_permission("Stock Reconciliation","write",doc=doc))}


@frappe.whitelist(methods=["POST"])
def manual_preview(reconciliation,row,event_id):
    doc=_context(reconciliation)
    row=frappe.parse_json(row) if isinstance(row,str) else row
    return journal.record(doc.name,doc.set_warehouse,[_entry(doc.set_warehouse,row,"Manual",event_id)],preview=True)


@frappe.whitelist(methods=["POST"])
def manual_confirm(reconciliation,row,event_id,preview_digest):
    doc=_context(reconciliation)
    row=frappe.parse_json(row) if isinstance(row,str) else row
    if not isinstance(preview_digest,str) or len(preview_digest)!=64:
        raise ValueError("Preview required")
    return journal.record(doc.name,doc.set_warehouse,[_entry(doc.set_warehouse,row,"Manual",event_id)],expected_preview=preview_digest)


@frappe.whitelist(methods=["POST"])
def excel_preview(reconciliation,workbook):
    doc=_context(reconciliation)
    entries,numbers,errors=parse_workbook(workbook,doc.name,doc.set_warehouse)
    result=journal.record(doc.name,doc.set_warehouse,entries,preview=True) if entries else {"outcomes":[],"errors":[]}
    result["errors"]=errors+[{"row":numbers[e["row"]-1],"message":e["message"]} for e in result["errors"]]
    for outcome in result["outcomes"]:
        outcome["row"]=numbers[outcome["row"]-1]
    result["valid"]=not result["errors"]
    return result


@frappe.whitelist(methods=["POST"])
def excel_confirm(reconciliation,workbook,preview_digest):
    doc=_context(reconciliation)
    entries,numbers,errors=parse_workbook(workbook,doc.name,doc.set_warehouse)
    if errors or not isinstance(preview_digest,str) or len(preview_digest)!=64:
        raise ValueError("Valid import preview required")
    return journal.record(doc.name,doc.set_warehouse,entries,expected_preview=preview_digest)


@frappe.whitelist()
def blind_rows(reconciliation):
    """Scope-filtered count sheet without ledger or previous count quantities."""
    from qcmc_logic.physical_count_baseline_v2 import _verify, DOCTYPE as BASELINE
    from qcmc_logic.physical_count_scope_v2 import CountScope
    doc=_context(reconciliation)
    row=frappe.db.get_value(BASELINE,{"reservation":doc.name},
        ["reservation","warehouse","captured_at","snapshot_json","snapshot_sha256"],as_dict=True)
    if not row:
        raise ValueError("Capture the V2 baseline before generating a blind count sheet")
    payload=_verify(row)
    if payload.get("reconciliation")!=doc.name or payload["warehouse"]!=doc.set_warehouse:
        raise ValueError("Baseline does not match reconciliation")
    scope=CountScope.from_payload(payload["warehouse"],payload["mode"],payload["selectors"])
    rows=[]
    for item,data in sorted(payload["items"].items()):
        uom=frappe.db.get_value("Item",item,"stock_uom")
        for loc in sorted(data["locations"]):
            if scope.covers(doc.set_warehouse,item,loc):
                rows.append({"item":item,"location":loc,"uom":uom})
    return {"reconciliation":doc.name,"warehouse":doc.set_warehouse,"rows":rows}


@frappe.whitelist()
def template(reconciliation):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    _context(reconciliation)
    book=Workbook()
    sheet=book.active
    sheet.title="Physical Count"
    sheet.append(HEADERS)
    for cell in sheet[1]:
        cell.font=Font(bold=True,color="FFFFFF")
        cell.fill=PatternFill("solid",fgColor="23435C")
    for col,width in zip("ABCDEFGH",(25,25,12,15,24,14,35,25)):
        sheet.column_dimensions[col].width=width
    sheet.freeze_panes="A2"
    out=BytesIO()
    book.save(out)
    frappe.response.update({"filename":"Physical_Count_Template.xlsx","filecontent":out.getvalue(),"type":"download"})
