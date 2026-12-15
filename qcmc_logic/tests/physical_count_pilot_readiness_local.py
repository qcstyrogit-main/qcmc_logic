"""Read-only local pilot readiness report; no identities or credentials returned."""
import frappe
from collections import Counter
from qcmc_logic.physical_count_reservation_v2 import _enabled
from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import AUDIT_TYPES,DENIED
from qcmc_logic.utils import check_warehouse_access,has_warehouse_access
from qcmc_logic.api.physical_count_tracked_desk_v2 import _permission
from qcmc_logic.api.warehouse_workflow import active_employee

def run():
    assert frappe.local.site=="erp.qcstyro.local" and not _enabled(),"Disabled ERP-Local only"
    flags={k:bool(v) for k,v in frappe.conf.items() if k.startswith("qcmc_physical_count_v2_")}
    assert not any(flags.values()),flags
    audit={}
    for dt in AUDIT_TYPES:
        m=frappe.get_meta(dt)
        audit[dt]=sum(any(p.get(k) for k in DENIED) for p in m.permissions)
    warehouses=frappe.get_all("Warehouse",filters={"is_group":0,"disabled":0},pluck="name")
    users=frappe.get_all("User",filters={"enabled":1,"user_type":"System User"},pluck="name")
    roles={"Stock Manager":0,"Stock User":0}
    routes=("zero","shortage","receipt","redistribution","mixed","unknown")
    ready={r:{"close":0,"cancel":0,"both":0,"employee_and_warehouse":0,"route_permission_prerequisites":0} for r in routes}
    counts=Counter()
    original=frappe.session.user
    try:
        for user in users:
            if user in ("Administrator","Guest"):continue
            rs=frappe.get_roles(user)
            for r in roles:
                if r in rs:roles[r]+=1
            if "Stock Manager" not in rs:continue
            frappe.set_user(user)
            employee=bool(frappe.db.exists("Employee",{"user_id":user,"status":"Active"}))
            allowed=sum(check_warehouse_access(user,w,require_transact=True) for w in warehouses)
            scoped=has_warehouse_access(user)
            counts["manager_active_employee"]+=int(employee)
            counts["manager_any_warehouse"]+=int(bool(allowed))
            counts["manager_unrestricted_warehouse"]+=int(not scoped)
            counts["manager_no_warehouse"]+=int(not allowed)
            for r in routes:
                close=_permission(r);cancel=_permission(r,True)
                ready[r]["close"]+=int(close);ready[r]["cancel"]+=int(cancel)
                ready[r]["both"]+=int(close and cancel)
                ready[r]["employee_and_warehouse"]+=int(close and cancel and employee and bool(allowed))
                ready[r]["route_permission_prerequisites"]+=int(close and cancel and bool(allowed) and (employee or r not in ("redistribution","mixed")))
            for dt in ("Batch","Serial No"):
                counts[dt+" create"]+=int(bool(frappe.has_permission(dt,ptype="create")))
            for action in ("create","submit","cancel"):
                counts["Location Transfer "+action]+=int(bool(frappe.has_permission("Location Transfer",ptype=action)))
    finally:
        frappe.set_user(original)
        frappe.db.rollback()
    return {"site":frappe.local.site,"all_flags_disabled":not any(flags.values()),"audit_doctypes":len(audit),"audit_doctypes_with_mutation_grants":sum(bool(v) for v in audit.values()),"enabled_non_admin_roles":roles,"leaf_warehouses":len(warehouses),"manager_readiness":dict(counts),"native_route_permissions":ready,"scope":"aggregate real role checks, not document-specific or a user assignment"}
