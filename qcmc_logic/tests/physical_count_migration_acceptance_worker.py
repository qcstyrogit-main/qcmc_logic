"""Scoped patch idempotence against a disposable copy, never source migrate."""
import sys,json,hashlib
from pathlib import Path
from uuid import uuid4
import frappe
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.physical_count_session_v2 import _table

def digest(value):
    return hashlib.sha256(json.dumps(value,default=str,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def run(sites,fresh=False):
    patch_file=Path(__file__).resolve().parents[1]/"patches.txt"
    names=[x.strip() for x in patch_file.read_text().splitlines() if x.startswith("qcmc_logic.patches.add_physical_count_v2_")]
    assert len(names)==27 and len(set(names))==27
    # Preserve the actual registered migration ordering.
    names=[x.strip() for x in patch_file.read_text().splitlines() if x.strip() in names or x.strip()=="qcmc_logic.patches.harden_physical_count_v2_audit_permissions"]
    from qcmc_logic.patches.add_physical_count_v2_commercial_reversal import DOCTYPE as REVERSAL
    from qcmc_logic.patches.add_physical_count_v2_delivery_evidence import DOCTYPE as DELIVERY
    with conn(sites):
        assert frappe.conf.get("pcv2_disposable_acceptance") and frappe.conf.db_name=="pcv2_acceptance"
        def inventory():
            # Actual row-content checksums, not merely row counts.
            out={}
            for dt in ("Stock Ledger Entry","GL Entry","Stock Entry","Stock Reconciliation","Storage Allocation","Warehouse Allocation Location","Location Transfer","Serial and Batch Bundle","Serial and Batch Entry","Warehouse Transfer"):
                out[dt]=frappe.db.sql("checksum table "+_table(dt)+" extended")[0][1]
                assert out[dt] is not None,dt
            return out
        def metadata(require_read_only=True):
            from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import AUDIT_TYPES
            types=[dt for dt in (*AUDIT_TYPES,REVERSAL,DELIVERY) if frappe.db.exists("DocType",dt)]
            result={}
            for dt in sorted(set(types)):
                doc=frappe.get_doc("DocType",dt)
                fields=[(f.fieldname,f.fieldtype,f.options,f.reqd,f.read_only,f.unique) for f in doc.fields]
                permissions=[(p.role,p.read,p.write,p.create,p.delete,p.submit,p.cancel,p.amend) for p in doc.permissions]
                indexes=frappe.db.sql("show index from "+_table(dt),as_dict=True)
                ix=sorted((r.Key_name,r.Seq_in_index,r.Column_name,r.Non_unique) for r in indexes)
                assert all(f.read_only for f in doc.fields),dt
                if require_read_only:
                    from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import DENIED
                    effective=frappe.get_meta(dt).permissions
                    assert len(effective)==1 and effective[0].role=="System Manager" and effective[0].read and not any(effective[0].get(k) for k in DENIED),(dt,permissions)
                    assert all(p.role=="System Manager" and p.read and not any((p.write,p.create,p.delete,p.submit,p.cancel,p.amend)) for p in doc.permissions) and len(doc.permissions)==1,(dt,permissions)
                key=doc.autoname.removeprefix("field:")
                assert any(i[2]==key and i[3]==0 for i in ix),(dt,key)
                result[dt]={"fields":fields,"permissions":permissions,"indexes":ix,"rows":frappe.db.sql("checksum table "+_table(dt)+" extended")[0][1]}
            field=frappe.get_meta("Warehouse Allocation Location").get_field("custom_pcv2_identity_json")
            if field:
                assert field.fieldtype=="Long Text" and field.read_only and field.no_copy
                result["allocation_field"]=(field.fieldname,field.fieldtype,field.read_only,field.no_copy)
            return result
        before=inventory()
        before_meta=metadata(False)
        if fresh:
            # Only remove exact empty V2 fixture schemas in the disposable
            # clone. Do not use this procedure on a working database.
            from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import AUDIT_TYPES
            assert Path(sites).resolve().parent.name.startswith("pcv2-acceptance-")
            existing=[dt for dt in (*AUDIT_TYPES,REVERSAL,DELIVERY) if frappe.db.exists("DocType",dt)]
            for dt in existing:
                assert frappe.db.count(dt)==0,("Refusing to remove nonempty audit schema",dt)
            assert not frappe.db.exists("Warehouse Allocation Location",{"custom_pcv2_identity_json":["is","set"]}),"Existing identity evidence prevents fresh simulation"
            for dt in reversed(existing):
                frappe.delete_doc("DocType",dt,ignore_permissions=True,force=True)
                frappe.db.commit()
                # Frappe may retain the old table after deleting metadata.
                frappe.db.sql("drop table if exists "+_table(dt))
            field=frappe.db.get_value("Custom Field",{"dt":"Warehouse Allocation Location","fieldname":"custom_pcv2_identity_json"},"name")
            assert field
            frappe.delete_doc("Custom Field",field,ignore_permissions=True,force=True)
            frappe.db.commit()
            frappe.db.sql("alter table "+_table("Warehouse Allocation Location")+" drop column custom_pcv2_identity_json")
            frappe.db.commit()
            frappe.clear_cache()
            assert not metadata(False),"Fresh schemas still present"
            before_meta={}
        results=[]
        for iteration in (1,2):
            for name in names:
                r=frappe.get_attr(name+".execute")()
                assert r.get("schema_ready") is True,name
                frappe.db.commit()
                results.append({"patch":name.split(".")[-1],"pass":iteration})
            frappe.clear_cache()
            current=metadata()
            assert inventory()==before,"Inventory data changed during scoped schema patches"
            if iteration==1:first=current
            else:assert first==current,"Repeated patch changed schema, permissions, indexes or records"
        # Installed source-derived schemas must remain intact. If any missing
        # were created in pass one, distinguish creation from idempotence.
        assert all((first.get(k)==v if k=="allocation_field" else all(first[k][f]==v[f] for f in ("fields","indexes","rows"))) for k,v in before_meta.items()),"Existing schema or audit evidence changed"
        changed=sum(first[k]["permissions"]!=v["permissions"] for k,v in before_meta.items() if k!="allocation_field")
        assert not any(frappe.conf.get("qcmc_physical_count_v2_"+k) for k in ("reservations","tracked_capture","tracked_reservations","tracked_persistent_close","tracked_desk","tracked_desk_posting","unknown_persistent_close"))
        return {"fixture":"PCV2-COMMIT-"+uuid4().hex[:12],"fresh":fresh,"passed":len(results),"patches":len(names),"schema_doctypes":len(first)-int("allocation_field" in first),"existing_doctypes":len(before_meta)-int("allocation_field" in before_meta),"inventory_tables_unchanged":len(before),"permission_rows_hardened":changed,"metadata_sha256":digest(first),"results":results}

if __name__=="__main__":print(json.dumps(run(sys.argv[1],len(sys.argv)>2 and sys.argv[2]=="fresh")))
