"""Local-only Legacy JO importer candidate; no external API, scheduler or auto-submit."""
import json
import hashlib
import re
from datetime import date, datetime
from decimal import Decimal

QUEUE = "Legacy Job Order Import"
SITE = "erp.qcstyro.local"
COMPANY = "Multiplast Corporation"
ROUTE = ("RMFS - MC1","WIP - MC1","FG - MC1")
MACHINES = {f"PRT{i}":f"PRINTER{i}" for i in range(1,5)}

class Hold(ValueError):
    pass

def require(ok, code):
    if not ok:
        raise Hold(code)

def guard_site(frappe):
    require(frappe.local.site == SITE, "HOLD_NONLOCAL_SITE")

def num(v):
    n = Decimal(str(v))
    require(n.is_finite(), "HOLD_NUMBER")
    return n

def unit(v):
    v = v.strip().upper()
    return "PC" if v in ("PC","PCS") else v

def materials(rows, factor=Decimal(1)):
    result={}
    for item,qty,uom in rows:
        require(item and item not in result and num(qty)>0, "HOLD_MATERIAL_ROW")
        result[item]=(num(qty)*factor,unit(uom))
    return result

def revision(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def prepare(row, policy):
    require(policy.get("enabled") is True, "HOLD_DISABLED")
    raw=row["source_snapshot"]
    require(isinstance(raw,str) and len(raw)<=100000, "HOLD_PAYLOAD_SIZE")
    digest=revision(raw)
    require(digest==row["source_revision"] and policy.get("approved",{}).get(row["name"])==digest, "HOLD_REVISION_APPROVAL")
    s=json.loads(raw)
    key="MC:"+s["jo"]
    require(s["company"]=="MC" and s["process"]=="CUPRT" and s["machine"] in MACHINES and re.fullmatch(r"[A-Z0-9-]{1,10}",s["jo"]), "HOLD_SCOPE")
    require(row["name"]==row["source_key"]==key and row["source_company"]=="MC" and row["source_jo"]==s["jo"], "HOLD_IDENTITY")
    created=datetime.fromisoformat(s["created"])
    require(policy.get("cutover") and created>=datetime.fromisoformat(policy["cutover"]) and created==datetime.fromisoformat(str(row["source_created"])), "HOLD_CUTOVER")
    qty=num(s["qty"])
    require(s["status"]=="ACTIVE" and num(s["issued"])==num(s["produced"])==0 and qty>0 and qty==qty.to_integral_value() and unit(s["uom"])=="PC","HOLD_SOURCE_STATE")
    require(s["ref_type"]=="TIL" and not s.get("sales_order"),"HOLD_REFERENCE_POLICY")
    require(len(s["schedule"])==1,"HOLD_SCHEDULE")
    a=s["schedule"][0]
    start,end,due=map(date.fromisoformat,(a["start"],a["end"],s["due"]))
    require(a["machine"]==s["machine"] and num(a["qty"])==qty and a["due"]==s["due"] and created.date()<=start<=end<=due,"HOLD_SCHEDULE")
    clock=policy.get("schedule_time","")
    require(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]",clock),"HOLD_SCHEDULE_TIME")
    t=s["target"]
    require(t["company"]==COMPANY and tuple(t["warehouses"])==ROUTE and t["operation"]=="PRINTING" and t["workstation"]==MACHINES[s["machine"]] and t["stock_uom"]=="PC","HOLD_ROUTE")
    expected=materials(s["materials"])
    require(expected and s["plain_item"] not in expected,"HOLD_PLAIN_ITEM")
    expected[s["plain_item"]]=(qty,"PC")
    payload=dict(doctype="Work Order",company=COMPANY,production_item=s["item"],bom_no=t["bom"],qty=int(qty),stock_uom="PC",source_warehouse=ROUTE[0],wip_warehouse=ROUTE[1],fg_warehouse=ROUTE[2],planned_start_date=a["start"]+" "+clock,expected_delivery_date=s["due"],custom_legacy_jo_no=s["jo"],custom_legacy_jo_key=key,custom_legacy_jo_revision=digest,use_multi_level_bom=0,reserve_stock=0)
    return s,expected,payload

def unique_index(frappe, table, col):
    return bool(frappe.db.sql("""SELECT INDEX_NAME FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND NON_UNIQUE=0
        GROUP BY INDEX_NAME HAVING COUNT(*)=1 AND MAX(COLUMN_NAME)=%s""",(table,col)))

def verify_wo(wo,payload,expected,machine):
    keys=("company","production_item","bom_no","source_warehouse","wip_warehouse","fg_warehouse","custom_legacy_jo_no","custom_legacy_jo_key","custom_legacy_jo_revision")
    require(wo.docstatus==0 and all(wo.get(k)==payload[k] for k in keys) and num(wo.qty)==num(payload["qty"]),"HOLD_WO_CHANGED")
    require(len(wo.operations)==1 and wo.operations[0].operation=="PRINTING" and wo.operations[0].workstation==machine,"HOLD_NATIVE_OPERATION")
    require(materials([(r.item_code,r.required_qty,r.stock_uom) for r in wo.required_items])==expected and all(r.source_warehouse==ROUTE[0] for r in wo.required_items),"HOLD_NATIVE_MATERIAL")

def validate_target(frappe,s,expected,payload):
    b=frappe.get_doc("BOM",payload["bom_no"])
    require(b.docstatus==1 and b.is_active and b.is_default and b.company==COMPANY and b.item==s["item"],"HOLD_BOM")
    require(frappe.get_all("BOM",filters={"item":s["item"],"company":COMPANY,"docstatus":1,"is_active":1,"is_default":1},pluck="name")==[b.name],"HOLD_BOM_AMBIGUOUS")
    item=frappe.db.get_value("Item",s["item"],["disabled","stock_uom"],as_dict=True)
    require(item and not item.disabled and item.stock_uom=="PC","HOLD_ITEM")
    require(len(b.operations)==1 and b.operations[0].operation=="PRINTING" and b.operations[0].workstation==MACHINES[s["machine"]],"HOLD_BOM_MACHINE")
    require(frappe.db.exists("Workstation",{"name":MACHINES[s["machine"]],"disabled":0}),"HOLD_WORKSTATION")
    for wh in ROUTE:
        require(frappe.db.exists("Warehouse",{"name":wh,"company":COMPANY,"is_group":0,"disabled":0}),"HOLD_WAREHOUSE")
    require(materials([(r.item_code,r.stock_qty,r.stock_uom) for r in b.items],num(payload["qty"])/num(b.quantity))==expected,"HOLD_BOM_MATERIAL")

def process_one(source_key):
    import frappe
    guard_site(frappe)
    policy=frappe.conf.get("legacy_job_order_import") or {}
    require(policy.get("enabled") is True,"HOLD_DISABLED")
    require(frappe.session.user==policy.get("service_user") and frappe.session.user not in (None,"Guest"),"HOLD_USER")
    require(frappe.has_permission("Work Order","create"),"HOLD_PERMISSION")
    require(unique_index(frappe,"tabWork Order","custom_legacy_jo_key") and unique_index(frappe,"tabLegacy Job Order Import","source_key"),"HOLD_UNIQUE_INDEX")
    try:
        rows=frappe.db.sql("SELECT * FROM `tabLegacy Job Order Import` WHERE name=%s FOR UPDATE",(source_key,),as_dict=True)
        require(len(rows)==1,"HOLD_QUEUE")
        row=rows[0]
        s,expected,payload=prepare(row,policy)
        machine=MACHINES[s["machine"]]
        existing=frappe.get_all("Work Order",filters={"custom_legacy_jo_key":source_key},pluck="name")
        require(len(existing)<=1,"HOLD_DUPLICATE")
        if existing:
            require(row.import_status=="Imported" and row.work_order==existing[0],"HOLD_EXISTING_IDENTITY")
            wo=frappe.get_doc("Work Order",existing[0])
            verify_wo(wo,payload,expected,machine)
            frappe.db.commit()
            return {"status":"NO_CHANGE","work_order":wo.name}
        require(row.import_status=="Pending" and not row.work_order,"HOLD_QUEUE_STATE")
        validate_target(frappe,s,expected,payload)
        require(not frappe.get_all("Work Order",filters={"company":COMPANY,"production_item":s["item"],"docstatus":["!=",2],"status":["not in",["Completed","Closed","Stopped"]]},pluck="name"),"HOLD_UNLINKED_OPEN_WO")
        wo=frappe.get_doc(payload)
        wo.get_items_and_operations_from_bom()
        wo.insert()
        verify_wo(frappe.get_doc("Work Order",wo.name),payload,expected,machine)
        frappe.db.set_value(QUEUE,source_key,{"import_status":"Imported","work_order":wo.name,"last_error":None})
        frappe.db.commit()
        return {"status":"IMPORTED_DRAFT","work_order":wo.name}
    except Exception:
        frappe.db.rollback()
        raise
