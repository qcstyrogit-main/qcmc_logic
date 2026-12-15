"""Real loopback HTTP with synthetic accounts and mobile device tokens.
All writes confined to the private disposable database and Redis.
"""
import sys,json,os,secrets
from pathlib import Path
from uuid import uuid4
from threading import Thread
from time import sleep
import frappe
from werkzeug.serving import make_server,WSGIRequestHandler
import requests
from qcmc_logic.tests.physical_count_committed_acceptance_worker import conn
from qcmc_logic.tests.physical_count_concurrent_receipt_v2_local_check import _receipt
from qcmc_logic.physical_count_identity_claim_v2 import claim_new
from qcmc_logic.physical_count_tracked_valuation_v2 import inspect as valuation
from qcmc_logic.api.mobile_auth import issue_device_token
from frappe.utils.password import set_encrypted_password

def run(sites):
    config=Path(sites)/"erp.qcstyro.local"/"site_config.json"
    cfg=json.loads(config.read_text())
    if cfg.get("db_name")!="pcv2_acceptance" or not cfg.get("pcv2_disposable_acceptance"):raise RuntimeError("Private site required")
    for k in ("reservations","tracked_capture","tracked_reservations","tracked_persistent_close","tracked_desk","tracked_desk_posting","unknown_persistent_close"):
        cfg["qcmc_physical_count_v2_"+k]=1
    cfg["developer_mode"]=1
    cfg["qcmc_mobile_token_rotation_enabled"]=1
    # Enable only the disposable instance; create fixture with normal guards.
    config.write_text(json.dumps(cfg))
    checks=[];users={};tokens={};creds={};families={};passwords={}
    with conn(sites):
        from qcmc_logic.patches.harden_physical_count_v2_audit_permissions import execute as harden
        harden();frappe.db.commit()
        from qcmc_logic.patches.add_physical_count_v2_commercial_reversal import execute as reversal_schema
        reversal_schema();frappe.db.commit()
        from qcmc_logic.patches.add_physical_count_v2_delivery_evidence import execute as delivery_schema
        delivery_schema();frappe.db.commit()
        ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
        source=frappe.get_doc("Item","EIEHB1BL50")
        wh=ref.set_warehouse;loc="B3GFAR2L1C10";uom=source.stock_uom
        cfg={"company":ref.company,"expense_account":frappe.db.get_value("Account",{"company":ref.company,"root_type":"Expense","is_group":0,"disabled":0},"name"),
             "cost_center":frappe.db.get_value("Cost Center",{"company":ref.company,"is_group":0,"disabled":0},"name")}
        other=frappe.db.get_value("Warehouse",{"company":ref.company,"is_group":0,"disabled":0,"name":["!=",wh]},"name");assert other
        suffix=uuid4().hex[:10]
        for role,roles in (("counter",["Stock User"]),("manager",["Stock User","Stock Manager"]),("approver",["Stock User","Stock Manager"]),("foreign",["Stock User"]),("denied",["Stock User"]),("no_role",[])):
            name="pcv2-"+role+"-"+suffix+"@example.invalid";key=secrets.token_hex(12);secret=secrets.token_hex(24)
            user=frappe.get_doc({"doctype":"User","email":name,"first_name":"PCV2 "+role,"enabled":1,"user_type":"System User","send_welcome_email":0,
                "roles":[{"role":r} for r in roles],"api_key":key}).insert(ignore_permissions=True)
            set_encrypted_password("User",user.name,secret,fieldname="api_secret")
            users[role]=user.name;creds[role]="token "+key+":"+secret
            from frappe.utils.password import update_password
            passwords[role]="Pc!"+secrets.token_hex(20)+"8a"
            update_password(user.name,passwords[role])
            # Explicit user-level warehouse access; denied user receives only other warehouse.
            meta=frappe.get_meta("Warehouse Access")
            child=next(f.fieldname for f in meta.fields if f.fieldtype=="Table" and f.options=="Allowed Warehouse")
            access=frappe.get_doc({"doctype":"Warehouse Access","user":user.name,child:[{"warehouse":other if role=="denied" else wh,"allow_transact":1,"allow_in_list_view":1,"is_default":1}]})
            access.insert(ignore_permissions=True)
            tok=issue_device_token(user.name,device_id="http-"+role)
            tokens[role]=tok.mobile_token;families[role]=tok.device_session
        # Independent family even with identical account and device label.
        other_token=issue_device_token(users["counter"],device_id="http-counter")
        tokens["same_user_other_family"]=other_token.mobile_token
        item="PCV2-COMMIT-"+uuid4().hex[:12].upper();batch=item+"-KNOWN"
        frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,"item_group":source.item_group,"stock_uom":uom,
            "custom_inventory_group":source.custom_inventory_group,"is_stock_item":1,"valuation_method":"FIFO","has_batch_no":1}).insert(ignore_permissions=True)
        claim_new({"item":item,"batch":batch,"serial":""})
        initial=_receipt(item,batch,"batch",wh,loc,cfg,uom)
        ref_sle=frappe.db.get_value("Stock Ledger Entry",{"voucher_no":initial["voucher"],"item_code":item,"is_cancelled":0},"name")
        frappe.db.commit()
    import frappe.app as app
    app._site="erp.qcstyro.local";app._sites_path=sites
    class Quiet(WSGIRequestHandler):
        def log(self,*args,**kwargs):pass
    server=make_server("127.0.0.1",0,app.application,threaded=False,request_handler=Quiet)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    base="http://127.0.0.1:"+str(server.server_port)+"/api/method/qcmc_logic.api."
    S="physical_count_tracked_scanner_v2.";D="physical_count_tracked_desk_v2.";R="physical_count_tracked_review_v2."
    def call(label,method,data=None,user=None,mobile=None,deny=False,expected=None,expected_message=None):
        body=dict(data or {});headers={"X-Frappe-Site-Name":"erp.qcstyro.local","Accept":"application/json"}
        if user:headers["Authorization"]=creds[user]
        if mobile:body["mobile_token"]=tokens.get(mobile,mobile)
        response=requests.post(base+method,json=body,headers=headers,timeout=20)
        try:r=response.json()
        except Exception:raise AssertionError(label+": non-JSON HTTP "+str(response.status_code))
        if deny:
            if response.status_code<400 or (expected and r.get("exc_type") not in expected):
                raise AssertionError(label+": expected denial; HTTP "+str(response.status_code)+" "+str(r.get("exc_type")))
            if expected_message and expected_message not in str(r.get("exception","")):raise AssertionError(label+": unexpected error reason")
        elif response.status_code!=200 or "message" not in r:
            raise AssertionError(label+": HTTP "+str(response.status_code)+" "+str(r.get("exc_type"))+" "+str(r.get("exception",""))[-500:]+" "+str(r.get("_server_messages",""))[-500:]+" "+str(r.get("exc",""))[-1300:])
        checks.append({"test":label,"http":response.status_code,"denied":deny})
        return r.get("message")
    def login_browser(role):
        client=requests.Session()
        client.headers.update({"X-Frappe-Site-Name":"erp.qcstyro.local","Accept":"application/json"})
        response=client.post(base+"login_scan.login",json={"username":users[role],"password":passwords[role],"device_id":"http-"+role,"device_name":"Private runtime fixture"},timeout=20)
        assert response.status_code==200,("password login HTTP",role,response.status_code)
        m=response.json()["message"]
        assert m["success"] and m["user"]["name"]==users[role] and m["csrf_token"] and m["mobile_token"] and m["sid"],{"success":m.get("success"),"matching_user":(m.get("user") or {}).get("name")==users[role],"csrf_present":bool(m.get("csrf_token")),"token_present":bool(m.get("mobile_token")),"sid_present":bool(m.get("sid"))}
        assert client.cookies.get("sid")==m["sid"],"No actual session cookie"
        client.headers["X-Frappe-CSRF-Token"]=m["csrf_token"]
        checks.append({"test":"actual password login and session cookie: "+role,"http":200})
        return client,m
    try:
        counter_browser,cl=login_browser("counter")
        manager_browser,ml=login_browser("manager")
        tokens["counter"]=cl["mobile_token"]
        with conn(sites):
            from qcmc_logic.api.mobile_auth import hash_mobile_token
            families["counter"]=frappe.db.get_value("Mobile Device Token",{"token_hash":hash_mobile_token(tokens["counter"])},"device_session")
            assert families["counter"]
        sid=str(uuid4());scope={"session_id":sid,"warehouse":wh};opening={**scope,"item":item,"device_id":"http-counter"}
        call("guest denied",S+"open_reserved_count",opening,deny=True,expected=["AuthenticationError","PermissionError"])
        call("invalid mobile token denied",S+"open_reserved_count",opening,mobile="invalid-token",deny=True,expected=["AuthenticationError"])
        call("stock role required",S+"open_reserved_count",opening,mobile="no_role",deny=True,expected=["PermissionError"])
        call("warehouse transaction access denied",S+"open_reserved_count",opening,mobile="denied",deny=True,expected=["PermissionError"])
        opened=call("real mobile token opens reserved count",S+"open_reserved_count",opening,mobile="counter")
        assert opened["actor"]==users["counter"] and opened["reservation_state"]=="Active"
        status={**scope,"device_id":"http-counter"}
        replacement_browser,replacement=login_browser("counter")
        tokens["same_user_other_family"]=replacement["mobile_token"]
        assert replacement["mobile_token"]!=tokens["counter"]
        replacement_browser.close()
        call("other owner denied",S+"session_status",status,mobile="foreign",deny=True,expected=["PermissionError"])
        call("wrong device denied",S+"session_status",{**status,"device_id":"wrong"},mobile="counter",deny=True,expected=["PermissionError"])
        e={"event_id":str(uuid4()),"baseline_sha256":opened["baseline"]["sha256"],"item":item,"warehouse":wh,"location":loc,"batch":batch,"serial":"","uom":uom,"quantity":"3","expected_previous":"0","action":"ADD","reason":""}
        call("API credentials alone cannot impersonate scanner",S+"session_status",status,user="counter",deny=True,expected=["AuthenticationError"])
        call("conflicting authenticated identities rejected",S+"session_status",status,user="manager",mobile="counter",deny=True,expected=["PermissionError"])
        for method,data in (
            ("open_reserved_count",opening),("open_count",opening),("session_status",status),
            ("sync",{**scope,"entries":[e]}),("finalize",{**scope,"manifest":[e["event_id"]],"pending":0}),
            ("abandon",{**scope,"reason":"Unauthorized abandonment"}),
            ("report_unknown_identity",{**scope,"record_id":str(uuid4()),"batch":item+"-FORGED","serial":"","location":loc,"qty":"1","reason":"Unauthorized observation"}),
            ("acquisition_preview",scope),
            ("acknowledge_acquisition",{**scope,"approval_id":str(uuid4()),"expected_sha256":"0"*64,"manifest":[],"pending":0}),
            ("recover_unknown_intent",{**status,"manifest":[],"observation":{},"confirm":True}),
            ("recover_acquisition_intent",{**status,"manifest":[],"approval_id":str(uuid4()),"expected_sha256":"0"*64,"confirm":True})):
            call("same-user different token family denied: "+method,S+method,data,mobile="same_user_other_family",deny=True,expected=["PermissionError"])
        with conn(sites):
            from qcmc_logic.patches.add_physical_count_v2_tracked_device_binding import DOCTYPE
            from qcmc_logic import physical_count_tracked_journal_v2 as journal
            binding=frappe.db.get_value(DOCTYPE,sid,["device_session","counter","device_label"],as_dict=True)
            assert (binding.device_session,binding.counter,binding.device_label)==(families["counter"],users["counter"],"http-counter")
            assert frappe.db.count(journal.EVENT,{"capture_session":sid})==0
            # Rotate the actual token within the existing family. Old grace
            # token remains usable only until its native grace expiration.
            from qcmc_logic.api.mobile_auth import hash_mobile_token
            from frappe.utils import add_to_date,now_datetime
            old_record=frappe.db.get_value("Mobile Device Token",{"token_hash":hash_mobile_token(tokens["counter"])},"name")
            frappe.db.set_value("Mobile Device Token",old_record,"issued_at",add_to_date(now_datetime(),days=-31))
            tokens["old_counter"]=tokens["counter"]
            frappe.db.commit()
        # Actual resume API with a clean HTTP cookie jar, not synthetic rotation.
        resumed=requests.Session()
        resumed.headers.update({"X-Frappe-Site-Name":"erp.qcstyro.local","Accept":"application/json"})
        res=resumed.post(base+"login_scan.resume_session",json={"mobile_token":tokens["counter"],"device_id":"http-counter"},timeout=20)
        assert res.status_code==200,("resume HTTP",res.status_code)
        rm=res.json()["message"]
        assert rm["success"] and rm["token_rotated"] and rm["device_session"]==families["counter"] and rm["mobile_token"]!=tokens["counter"] and rm["csrf_token"]
        assert resumed.cookies.get("sid")==rm["sid"]
        tokens["counter"]=rm["mobile_token"]
        resumed.headers["X-Frappe-CSRF-Token"]=rm["csrf_token"]
        checks.append({"test":"real resume API rotates aged token within original family","http":200})
        resumed_status=resumed.post(base+S+"session_status",json={**status,"mobile_token":tokens["counter"]},timeout=20)
        assert resumed_status.status_code==200 and resumed_status.json()["message"]["state"]=="Open"
        checks.append({"test":"resumed cookie and rotated mobile token preserve original count","http":200})
        assert call("same family rotated token exact opening retry",S+"open_reserved_count",opening,mobile="counter")["session_id"]==sid
        assert call("same family valid grace token status",S+"session_status",status,mobile="old_counter")["state"]=="Open"
        with conn(sites):
            frappe.db.set_value("Mobile Device Token",old_record,"grace_expires_at",add_to_date(now_datetime(),minutes=-1));frappe.db.commit()
        call("expired grace token rejected",S+"session_status",status,mobile="old_counter",deny=True,expected=["AuthenticationError"])
        call("malformed JSON rejected as client error",S+"sync",{**scope,"entries":"["},mobile="counter",deny=True,expected=["TrackedRequestError"])
        assert checks[-1]["http"]==400
        call("empty event batch rejected as client error",S+"sync",{**scope,"entries":[]},mobile="counter",deny=True,expected=["TrackedRequestError"])
        assert checks[-1]["http"]==400
        def scanner_cookie_call(method,data):
            rr=resumed.post(base+S+method,json={**data,"mobile_token":tokens["counter"]},timeout=20)
            assert rr.status_code==200,(method,rr.status_code,rr.json().get("exc_type"))
            checks.append({"test":"resumed scanner cookie "+method,"http":200})
            return rr.json()["message"]
        assert scanner_cookie_call("sync",{**scope,"entries":[e]})["outcomes"][0]["event_id"]==e["event_id"]
        assert scanner_cookie_call("sync",{**scope,"entries":[e]})["outcomes"][0]["replayed"]
        assert scanner_cookie_call("finalize",{**scope,"manifest":[e["event_id"]],"pending":0})["state"]=="Finalized"
        call("counter cannot review",D+"detail",scope,user="counter",deny=True,expected=["PermissionError"])
        call("manager cannot access scanner owner status",S+"session_status",status,user="manager",deny=True,expected=["AuthenticationError"])
        def cookie_call(client,method,data,expected=200,csrf=True):
            headers={} if csrf else {"X-Frappe-CSRF-Token":"invalid-csrf"}
            rr=client.post(base+method,json=data,headers=headers,timeout=20)
            assert rr.status_code==expected,(method,rr.status_code,rr.json().get("exc_type"))
            checks.append({"test":"cookie Desk "+method+(" (invalid CSRF)" if not csrf else ""),"http":rr.status_code})
            return rr.json().get("message")
        cookie_call(counter_browser,D+"detail",scope,403)
        cookie_call(manager_browser,D+"detail",scope,400,csrf=False)
        d=cookie_call(manager_browser,D+"detail",scope)
        assert d["route"]=="zero" and not d["can_close"]
        digest=d["review"]["plan_digest"]
        cookie_call(manager_browser,R+"decide",{**scope,"record_id":str(uuid4()),"expected_digest":digest,"decision":"Reviewed","reason":"Synthetic HTTP acceptance"})
        d=call("manager close preview",D+"detail",scope,user="manager");assert d["can_close"]
        close={**scope,"route":"zero","expected_digest":digest,"confirm":True}
        call("counter cannot close",D+"close",close,user="counter",deny=True,expected=["PermissionError"])
        call("explicit confirmation required",D+"close",{**close,"confirm":False},user="manager",deny=True,expected=["PermissionError"])
        closed=cookie_call(manager_browser,D+"close",close);assert closed["state"]=="Closed" and closed["zero_adjustment"]
        assert call("exact HTTP close retry",D+"close",close,user="manager")["replayed"]
        assert call("scanner sees committed close",S+"session_status",status,mobile="counter")["state"]=="Closed"
        cancel={**scope,"publication_sha256":closed["publication_sha256"],"reason":"Synthetic HTTP audit cancellation","confirm":True}
        cancelled=cookie_call(manager_browser,D+"cancel",cancel);assert cancelled["state"]=="Cancelled"
        assert call("scanner sees committed cancellation",S+"session_status",status,mobile="counter")["state"]=="Cancelled"
        with conn(sites):
            v=valuation(item,wh);assert v["quantity"]==3 and v["stock_value"]==30
        # A pre-binding legacy capture cannot be claimed by a fresh token.
        legacy_id=str(uuid4())
        with conn(sites):
            from qcmc_logic import physical_count_tracked_journal_v2 as journal
            frappe.set_user(users["counter"])
            journal.open_capture(legacy_id,item,wh,"http-counter")
            frappe.db.commit()
        legacy={**opening,"session_id":legacy_id}
        call("unbound legacy capture cannot be claimed",S+"open_count",legacy,mobile="counter",deny=True,expected=["PermissionError"])
        call("unbound legacy capture status denied",S+"session_status",{**status,"session_id":legacy_id},mobile="counter",deny=True,expected=["PermissionError"])
        with conn(sites):
            assert not frappe.db.exists(DOCTYPE,legacy_id)
            frappe.set_user(users["counter"])
            journal.abandon_capture(legacy_id,wh,"Private legacy fixture cleanup")
            frappe.db.commit()
        routes=[];fixtures=[]
        for serial in (False,True):
            route_item=item;known=batch;route_sle=ref_sle;original=3;master="Batch"
            if serial:
                route_item="PCV2-COMMIT-"+uuid4().hex[:12].upper();fixtures.append(route_item)
                known=route_item+"-KNOWN";original=1;master="Serial No"
                with conn(sites):
                    src=frappe.get_doc("Item",item)
                    frappe.get_doc({"doctype":"Item","item_code":route_item,"item_name":route_item,"item_group":src.item_group,"stock_uom":uom,
                        "custom_inventory_group":src.custom_inventory_group,"is_stock_item":1,"valuation_method":"FIFO","has_serial_no":1}).insert(ignore_permissions=True)
                    claim_new({"item":route_item,"batch":"","serial":known})
                    initial_serial=_receipt(route_item,known,"serial",wh,loc,cfg,uom)
                    route_sle=frappe.db.get_value("Stock Ledger Entry",{"voucher_no":initial_serial["voucher"],"item_code":route_item,"is_cancelled":0},"name")
                    frappe.db.commit()
            usid=str(uuid4());uscope={"session_id":usid,"warehouse":wh};new_batch=route_item+"-NEW"
            uopen=call("unknown identity reserved count",S+"open_reserved_count",{**uscope,"item":route_item,"device_id":"http-counter"},mobile="counter")
            ue={**e,"event_id":str(uuid4()),"baseline_sha256":uopen["baseline"]["sha256"],"item":route_item,"batch":"" if serial else known,"serial":known if serial else "","quantity":str(original)}
            call("unknown flow known identity sync",S+"sync",{**uscope,"entries":[ue]},mobile="counter")
            oid=str(uuid4());decision_id=str(uuid4());approval_id=str(uuid4())
            obs={**uscope,"record_id":oid,"batch":"" if serial else new_batch,"serial":new_batch if serial else "","location":loc,"qty":"1","reason":"Synthetic unknown identity HTTP test"}
            call("unknown observation recorded",S+"report_unknown_identity",obs,mobile="counter")
            call("counter cannot investigate own observation",R+"investigate_unknown_identities",uscope,user="counter",deny=True,expected=["PermissionError"])
            inv=call("independent investigation",R+"investigate_unknown_identities",uscope,user="manager")
            evidence=inv["observations"][0]["evidence"]["evidence_sha256"]
            decision={**uscope,"record_id":decision_id,"observation_id":oid,"expected_evidence_sha256":evidence,"decision":"Potential excess","reason":"Verified comparable receipt","proposed_rate":10,"source_reference":route_sle}
            call("independent investigation decision",R+"decide_unknown_identity",decision,user="manager")
            a={**uscope,"record_id":approval_id,"observation_id":oid,"decision_id":decision_id,"expense_account":cfg["expense_account"],"cost_center":cfg["cost_center"],"acquisition_reference":"Synthetic acquisition evidence","acquisition_explanation":"Independent synthetic acquisition attestation"}
            call("investigator cannot approve acquisition",D+"approve_acquisition",a,user="manager",deny=True,expected=["PermissionError"])
            approval=call("separate manager acquisition approval",D+"approve_acquisition",a,user="approver")
            digest2=approval["approval_sha256"]
            uclose={**uscope,"route":"unknown","expected_digest":digest2,"approval_id":approval_id,"confirm":True}
            call("unacknowledged acquisition cannot close",D+"close",uclose,user="approver",deny=True)
            preview=call("counter sees exact acquisition",S+"acquisition_preview",uscope,mobile="counter")
            assert preview["acquisition_sha256"]==digest2 and preview["approval"]["record_id"]==approval_id
            ack={**uscope,"approval_id":approval_id,"expected_sha256":digest2,"manifest":[ue["event_id"]],"pending":0}
            call("wrong acquisition checksum rejected",S+"acknowledge_acquisition",{**ack,"expected_sha256":"0"*64},mobile="counter",deny=True,expected=["TrackedRequestError"])
            assert checks[-1]["http"]==400
            call("counter acknowledges acquisition",S+"acknowledge_acquisition",ack,mobile="counter")
            assert call("exact acknowledgment retry",S+"acknowledge_acquisition",ack,mobile="counter")["replayed"]
            sleep(1.1)
            ud=call("native posting permission preview",D+"detail",uscope,user="approver")
            if not ud["can_close"]:
                assert any("creation permission" in b for b in ud["blockers"]),ud["blockers"]
                call("missing native master creation permission denied",D+"close",uclose,user="approver",deny=True,expected=["PermissionError"])
            # Assign an existing native master role only to the synthetic user
            # in the disposable copy. Never change source role permissions.
            with conn(sites):
                roles=sorted({p.role for p in frappe.get_meta(master).permissions if p.create and p.permlevel==0 and p.role not in ("Administrator","All","Guest","Stock Manager","Stock User")})
                if not roles and not ud["can_close"]:raise AssertionError("No existing identity creation role; private permission fixture required")
                if not ud["can_close"]:
                    role=roles[0]
                    frappe.get_doc("User",users["approver"]).add_roles(role)
                key=secrets.token_hex(12);secret=secrets.token_hex(24)
                frappe.db.set_value("User",users["approver"],"api_key",key)
                set_encrypted_password("User",users["approver"],secret,fieldname="api_secret")
                creds["approver"]="token "+key+":"+secret
                frappe.db.commit()
                frappe.clear_cache(user=users["approver"])
            ud=call("authorized native master permission preview",D+"detail",uscope,user="approver")
            assert ud["can_close"],ud["blockers"]
            uclosed=call("actual HTTP unknown receipt close",D+"close",uclose,user="approver")
            assert uclosed["state"]=="Closed" and len(uclosed["native_vouchers"])==1
            assert call("exact native HTTP close retry",D+"close",uclose,user="approver")["replayed"]
            ustatus={**uscope,"device_id":"http-counter"}
            assert call("scanner sees native committed close",S+"session_status",ustatus,mobile="counter")["state"]=="Closed"
            with conn(sites):
                v=valuation(route_item,wh);assert v["quantity"]==original+1 and v["stock_value"]==(original+1)*10
                assert frappe.db.exists(master,new_batch)
                voucher=uclosed["native_vouchers"][0]["voucher"]
                allocation=uclosed["native_vouchers"][0]["allocation"]
                assert frappe.db.get_value("Stock Entry",voucher,"docstatus")==1
                assert frappe.db.get_value("Storage Allocation",allocation,"docstatus")==1
                assert frappe.db.get_value("Stock Entry",voucher,"owner")==users["approver"]
                detail=frappe.db.get_value("Stock Entry Detail",{"parent":voucher,"item_code":route_item},"name")
                assert detail
                assert frappe.db.get_value("Stock Entry Detail",detail,"valuation_rate")==10
                # Real role stays masked outside the approved posting scope.
                frappe.set_user(users["approver"])
                try:
                    masked=frappe.db.get_value("Stock Entry Detail",detail,"valuation_rate")
                    assert masked=="XXXXXXXX",repr(masked)
                    assert "valuation_rate" in {f.fieldname for f in frappe.get_meta("Stock Entry Detail").get_masked_fields()}
                finally:frappe.set_user("Administrator")
            checks.append({"test":"native posting owner preserved and valuation masking unchanged outside scope","verified":True})
            # Native stock ledger replay in a fresh connection, no receipt context.
            with conn(sites):
                from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost
                from qcmc_logic.physical_count_tracked_receipt_rehearsal_v2 import _ctx
                assert _ctx.get() is None
                from qcmc_logic.overrides.pcv2_serial_batch_bundle import _published_rate
                bundle_id=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":voucher,"is_cancelled":0},"serial_and_batch_bundle")
                bundle=frappe.get_doc("Serial and Batch Bundle",bundle_id)
                assert _published_rate(bundle) is None
                frappe.flags.through_repost_item_valuation=True
                try:
                    assert _published_rate(bundle)==10
                    baseline_bundle=frappe.db.get_value("Stock Ledger Entry",route_sle,"serial_and_batch_bundle")
                    assert _published_rate(frappe.get_doc("Serial and Batch Bundle",baseline_bundle)) is None
                    try:bundle.set_incoming_rate_for_inward_transaction(row={"valuation_rate":11},save=False)
                    except ValueError as exc:assert "supplied valuation mismatch" in str(exc)
                    else:raise AssertionError("Conflicting supplied rate accepted")
                    from qcmc_logic import physical_count_tracked_publication_v2 as pub
                    frappe.db.savepoint("pcv2_repost_tamper")
                    try:
                        frappe.db.set_value(pub.PUBLICATION,usid,"payload_sha256","0"*64)
                        try:_published_rate(bundle)
                        except ValueError as exc:assert "checksum mismatch" in str(exc)
                        else:raise AssertionError("Tampered repost evidence accepted")
                    finally:frappe.db.rollback(save_point="pcv2_repost_tamper")
                finally:frappe.flags.through_repost_item_valuation=False
                sle=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":voucher,"is_cancelled":0},["posting_date","posting_time"],as_dict=True)
                job=frappe.get_doc({"doctype":"Repost Item Valuation","based_on":"Transaction","voucher_type":"Stock Entry","voucher_no":voucher,"company":cfg["company"],"posting_date":sle.posting_date,"posting_time":sle.posting_time})
                job.insert(ignore_permissions=True);job.submit()
                frappe.db.commit()
                job_name=job.name
            from qcmc_logic.tests.physical_count_queued_repost_acceptance import enqueue_repost
            enqueue_repost(sites,job_name,users["approver"])
            with conn(sites):
                v=valuation(route_item,wh)
                assert v["quantity"]==original+1 and v["stock_value"]==(original+1)*10,("Native replay valuation",v["quantity"],v["stock_value"])
                from qcmc_logic.physical_count_tracked_close_rehearsal_v2 import _verify_gl
                from decimal import Decimal
                _verify_gl(frappe.get_doc("Stock Entry",voucher),Decimal(10))
                frappe.db.commit()
            checks.append({"test":"queued native RQ receipt repost preserves ledger and GL; exact evidence and conflicting rate guarded","verified":True})
            if serial:
                from qcmc_logic.tests.physical_count_persistent_delivery_acceptance import run as persistent_delivery,concurrent_serial_pick
                concurrent_serial_pick(sites,checks,route_item,wh,loc,known)
                persistent_delivery(sites,checks,route_item,wh,loc,known,serial=True)
            uc={**uscope,"publication_sha256":uclosed["publication_sha256"],"reason":"Synthetic HTTP acquisition cancellation","confirm":True}
            call("actual HTTP native cancellation",D+"cancel",uc,user="approver")
            assert call("exact native HTTP cancellation retry",D+"cancel",uc,user="approver")["replayed"]
            assert call("scanner sees native committed cancellation",S+"session_status",ustatus,mobile="counter")["state"]=="Cancelled"
            with conn(sites):
                v=valuation(route_item,wh);assert v["quantity"]==original and v["stock_value"]==original*10
                from qcmc_logic.physical_count_tracked_mixed_v2 import _cancelled
                _cancelled(frappe.get_doc("Stock Entry",voucher))
                assert frappe.db.get_value("Storage Allocation",allocation,"docstatus")==2
                assert frappe.db.exists(master,new_batch)
                frappe.db.commit()
            checks.append({"test":"native committed receipt and cancellation valuation and GL verified","verified":True})
            routes.append({"route":"unknown_serial" if serial else "unknown_batch","original_qty":original,"closed_qty":original+1,"cancelled_qty":original,"original_value":original*10,"closed_value":(original+1)*10,"reposted_value":(original+1)*10,"cancelled_value":original*10})
        # Known-batch excess using an independently reviewed count.
        route_item="PCV2-COMMIT-"+uuid4().hex[:12].upper();fixtures.append(route_item)
        known=route_item+"-KNOWN"
        with conn(sites):
            src=frappe.get_doc("Item",item)
            frappe.get_doc({"doctype":"Item","item_code":route_item,"item_name":route_item,"item_group":src.item_group,"stock_uom":uom,
                "custom_inventory_group":src.custom_inventory_group,"is_stock_item":1,"valuation_method":"FIFO","has_batch_no":1}).insert(ignore_permissions=True)
            claim_new({"item":route_item,"batch":known,"serial":""})
            _receipt(route_item,known,"batch",wh,loc,cfg,uom);frappe.db.commit()
        ks={"session_id":str(uuid4()),"warehouse":wh}
        ko=call("known excess reserved count",S+"open_reserved_count",{**ks,"item":route_item,"device_id":"http-counter"},mobile="counter")
        ke={**e,"event_id":str(uuid4()),"baseline_sha256":ko["baseline"]["sha256"],"item":route_item,"batch":known,"quantity":"4"}
        call("known excess sync",S+"sync",{**ks,"entries":[ke]},mobile="counter")
        call("known excess finalize",S+"finalize",{**ks,"manifest":[ke["event_id"]],"pending":0},mobile="counter")
        kd=call("known excess review",D+"detail",ks,user="manager");assert kd["route"]=="receipt"
        kdigest=kd["review"]["plan_digest"];kaid=str(uuid4())
        call("known excess independent review",R+"decide",{**ks,"record_id":str(uuid4()),"expected_digest":kdigest,"decision":"Reviewed","reason":"Synthetic known excess review"},user="manager")
        call("known excess rate approval",R+"approve_excess",{**ks,"record_id":kaid,"expected_digest":kdigest,"batch":known,"rate":10,"reason":"Reviewed comparable native receipt","expense_account":cfg["expense_account"],"cost_center":cfg["cost_center"]},user="manager")
        sleep(1.1)
        kc={**ks,"route":"receipt","expected_digest":kdigest,"approval_id":kaid,"confirm":True}
        from qcmc_logic import physical_count_tracked_reservation_v2 as reserved,physical_count_tracked_publication_v2 as pub
        from qcmc_logic.tests.physical_count_concurrent_repost_acceptance import draft,submit_before_close,close_before_submit,submit_before_cancel,cancel_before_submit
        with conn(sites):
            historical=frappe.get_all("Stock Ledger Entry",filters={"item_code":route_item,"warehouse":wh,"is_cancelled":0},fields=["posting_date","posting_time"],order_by="posting_datetime, creation",limit=1)[0]
        early_job=draft(sites,route_item,wh,cfg["company"],historical.posting_date,historical.posting_time)
        outcome=submit_before_close(sites,early_job,users["manager"],kc)
        checks.append({"test":"concurrent native repost submission wins over tracked closing",**outcome})
        kd=call("new queued repost blocks Desk close preview",D+"detail",ks,user="manager")
        assert not kd["can_close"] and "Outstanding native valuation repost prevents tracked closing" in kd["blockers"]
        call("new queued repost blocks HTTP closing",D+"close",kc,user="manager",deny=True,expected_message="Outstanding native valuation repost prevents tracked closing")
        with conn(sites):
            assert valuation(route_item,wh)["stock_value"]==30 and frappe.db.get_value(reserved.DOCTYPE,ks["session_id"],"reservation_state")=="Active"
            assert not frappe.db.exists(pub.PUBLICATION,ks["session_id"])
        # Ordinary historical receipt is replayed before any publication, as
        # native Administrator (no override/unmask), to clear the queued job.
        enqueue_repost(sites,early_job,"Administrator")
        with conn(sites):
            assert valuation(route_item,wh)["stock_value"]==30
        kd=call("known excess close preview",D+"detail",ks,user="manager");assert kd["can_close"],kd["blockers"]
        late_job=draft(sites,route_item,wh,cfg["company"],historical.posting_date,historical.posting_time)
        kclosed,outcome=close_before_submit(sites,late_job,users["manager"],kc)
        assert kclosed["state"]=="Closed" and not kclosed["replayed"]
        checks.append({"test":"concurrent tracked closing wins; historical repost rejected",**outcome})
        assert call("known excess exact HTTP close replay",D+"close",kc,user="manager")["replayed"]
        kv=kclosed["native_vouchers"][0]["voucher"]
        with conn(sites):
            v=valuation(route_item,wh);assert v["quantity"]==4 and v["stock_value"]==40
            from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost
            sl=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":kv,"is_cancelled":0},["posting_date","posting_time"],as_dict=True)
            job=frappe.get_doc({"doctype":"Repost Item Valuation","based_on":"Transaction","voucher_type":"Stock Entry","voucher_no":kv,"company":cfg["company"],"posting_date":sl.posting_date,"posting_time":sl.posting_time})
            job.insert(ignore_permissions=True);job.submit();frappe.db.commit()
            job_name=job.name
        # Native backdated Material Receipt after an immutable publication.
        # A savepoint confines even a failed negative test to private data.
        with conn(sites):
            from frappe.utils import get_datetime
            from datetime import timedelta
            before=get_datetime(str(sl.posting_date)+" "+str(sl.posting_time))-timedelta(seconds=1)
            frappe.db.savepoint("pcv2_backdated_attempt")
            try:
                d=frappe.new_doc("Stock Entry")
                d.company,d.purpose,d.stock_entry_type=cfg["company"],"Material Receipt","Material Receipt"
                d.posting_date,d.posting_time=before.date(),before.time();d.set_posting_time=1
                d.apply_putaway_rule=0
                if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
                if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
                d.append("items",{"item_code":route_item,"qty":1,"uom":uom,"stock_uom":uom,"conversion_factor":1,"t_warehouse":wh,"basic_rate":10,"basic_amount":10,"set_basic_rate_manually":1,"expense_account":cfg["expense_account"],"cost_center":cfg["cost_center"],"use_serial_batch_fields":1,"batch_no":known})
                d.insert(ignore_permissions=True)
                try:d.submit()
                except frappe.ValidationError as exc:assert "Backdated inventory movement" in str(exc),str(exc)
                else:raise AssertionError("Backdated native Stock Entry accepted after tracked publication")
            finally:frappe.db.rollback(save_point="pcv2_backdated_attempt")
            v=valuation(route_item,wh);assert v["quantity"]==4 and v["stock_value"]==40
        checks.append({"test":"backdated native receipt prevented before ledger posting","verified":True})
        from qcmc_logic.tests.physical_count_http_cutoff_acceptance import run as cutoff_acceptance
        cutoff_acceptance(sites,checks,route_item,wh,loc,known,kclosed["publication_sha256"])
        pending_cancel={**ks,"publication_sha256":kclosed["publication_sha256"],"reason":"Synthetic known excess cancellation","confirm":True}
        kd=call("queued repost blocks Desk cancellation preview",D+"detail",ks,user="manager")
        assert not kd["can_cancel"] and "Outstanding native valuation repost prevents tracked cancellation" in kd["blockers"]
        call("pending native repost blocks cancellation",D+"cancel",pending_cancel,user="manager",deny=True,expected_message="Outstanding native valuation repost prevents tracked cancellation")
        with conn(sites):
            v=valuation(route_item,wh);assert v["quantity"]==4 and v["stock_value"]==40
            assert frappe.db.get_value("Stock Entry",kv,"docstatus")==1
            assert frappe.db.get_value("Repost Item Valuation",job_name,"status")=="Queued"
        enqueue_repost(sites,job_name,users["manager"])
        with conn(sites):
            v=valuation(route_item,wh);assert v["quantity"]==4 and v["stock_value"]==40
            _verify_gl(frappe.get_doc("Stock Entry",kv),Decimal(10));frappe.db.commit()
        checks.append({"test":"known excess queued native RQ repost and GL verified","verified":True})
        from qcmc_logic.tests.physical_count_positive_commercial_acceptance import run as commercial_reverse
        commercial_reverse(sites,checks,route_item,wh,loc,known,pending=False)
        from qcmc_logic.tests.physical_count_delivery_acceptance import run as delivery_acceptance
        delivery_acceptance(sites,checks,route_item,wh,loc,known)
        from qcmc_logic.tests.physical_count_historical_repost_acceptance import run as historical_repost
        historical_repost(sites,checks,route_item,wh,cfg["company"],kv,sl,users["manager"],kclosed["publication_sha256"])
        scoped_job=draft(sites,route_item,wh,cfg["company"],sl.posting_date,sl.posting_time)
        outcome=submit_before_cancel(sites,scoped_job,users["manager"],pending_cancel)
        checks.append({"test":"concurrent native repost submission wins over tracked cancellation",**outcome})
        kd=call("item warehouse repost blocks Desk cancellation preview",D+"detail",ks,user="manager")
        assert not kd["can_cancel"] and "Outstanding native valuation repost prevents tracked cancellation" in kd["blockers"]
        call("item warehouse pending repost blocks cancellation",D+"cancel",pending_cancel,user="manager",deny=True,expected_message="Outstanding native valuation repost prevents tracked cancellation")
        def active_repost_check():
            kd=call("active native worker blocks Desk cancellation preview",D+"detail",ks,user="manager")
            assert not kd["can_cancel"] and "Outstanding native valuation repost prevents tracked cancellation" in kd["blockers"]
            call("active native worker blocks cancellation",D+"cancel",pending_cancel,user="manager",deny=True,expected_message="Outstanding native valuation repost prevents tracked cancellation")
            with conn(sites):
                assert frappe.db.get_value("Stock Entry",kv,"docstatus")==1
                assert frappe.db.get_value("Repost Item Valuation",scoped_job,"status")=="In Progress"
                v=valuation(route_item,wh);assert v["quantity"]==4 and v["stock_value"]==40
        enqueue_repost(sites,scoped_job,users["manager"],while_running=active_repost_check)
        with conn(sites):
            v=valuation(route_item,wh);assert v["quantity"]==4 and v["stock_value"]==40
            _verify_gl(frappe.get_doc("Stock Entry",kv),Decimal(10));frappe.db.commit()
        checks.append({"test":"item warehouse queued native RQ repost preserves valuation and GL","verified":True})
        from qcmc_logic.tests.physical_count_committed_commercial_acceptance import run as committed_wrr
        committed_wrr(sites,checks,route_item,wh,loc,known,kclosed["publication_sha256"])
        cancelled,outcome=cancel_before_submit(sites,late_job,users["manager"],pending_cancel)
        assert cancelled["state"]=="Cancelled" and not cancelled["replayed"]
        checks.append({"test":"concurrent tracked cancellation wins; historical repost rejected",**outcome})
        assert call("known excess exact HTTP cancellation replay",D+"cancel",pending_cancel,user="manager")["replayed"]
        with conn(sites):
            v=valuation(route_item,wh);assert v["quantity"]==3 and v["stock_value"]==30
            _cancelled(frappe.get_doc("Stock Entry",kv))
        routes.append({"route":"known_batch_excess","original_qty":3,"closed_qty":4,"cancelled_qty":3,"original_value":30,"closed_value":40,"reposted_value":40,"cancelled_value":30})
        with conn(sites):
            jobs=frappe.get_all("Repost Item Valuation",filters={"docstatus":1,"status":"Queued","based_on":"Item and Warehouse","item_code":route_item,"warehouse":wh},pluck="name")
        for job in jobs:enqueue_repost(sites,job,"Administrator")
        from qcmc_logic.tests.physical_count_persistent_delivery_acceptance import run as persistent_delivery
        persistent_delivery(sites,checks,route_item,wh,loc,known,commit=True)
        from qcmc_logic.tests.physical_count_http_adjustment_acceptance import run as adjustments
        more,extra_fixtures=adjustments(sites,call,checks,users,creds,wh,loc,uom,cfg,item)
        routes.extend(more);fixtures.extend(extra_fixtures)
        # Lost-device recovery is a separate abandonment, never a takeover.
        L="physical_count_tracked_recovery_v2."
        from qcmc_logic.patches.add_physical_count_v2_lost_device_recovery import DOCTYPE as LOSS
        from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
        for finalized in (False,True):
            lost_client,lost_login=login_browser("counter")
            tokens["lost"]=lost_login["mobile_token"]
            ls={"session_id":str(uuid4()),"warehouse":wh}
            lo={**ls,"item":item,"device_id":"http-counter"}
            opened=call("lost-device fixture open",S+"open_reserved_count",lo,mobile="lost")
            ev={**e,"event_id":str(uuid4()),"baseline_sha256":opened["baseline"]["sha256"]}
            call("lost-device fixture sync",S+"sync",{**ls,"entries":[ev]},mobile="lost")
            if finalized:call("lost-device finalized fixture",S+"finalize",{**ls,"manifest":[ev["event_id"]],"pending":0},mobile="lost")
            call("counter cannot authorize lost device recovery",L+"lost_device_preview",ls,user="counter",deny=True,expected=["PermissionError"])
            call("unauthorized warehouse recovery denied",L+"lost_device_preview",ls,user="denied",deny=True,expected=["PermissionError"])
            before=call("lost device preview while original token valid",L+"lost_device_preview",ls,user="manager")
            assert not before["can_recover"] and before["evidence"]["event_ids"]==[ev["event_id"]]
            recovery={**ls,"expected_sha256":before["evidence_sha256"],"reason":"Synthetic lost scanner incident","confirm":True}
            call("live family cannot be released by lost device path",L+"recover_lost_device",recovery,user="manager",deny=True,expected=["PermissionError"])
            # Actual logout revokes the original family; no ownership rebind.
            out=lost_client.post(base+"login_scan.logout",json={"mobile_token":tokens["lost"]},timeout=20)
            assert out.status_code==200 and out.json()["message"]["success"]
            fresh=call("revoked original device recovery preview",L+"lost_device_preview",ls,user="manager")
            assert fresh["can_recover"] and fresh["evidence"]["device_revoked"] and fresh["evidence"]["event_ids"]==[ev["event_id"]]
            call("stale recovery evidence rejected",L+"recover_lost_device",recovery,user="manager",deny=True)
            recovery["expected_sha256"]=fresh["evidence_sha256"]
            call("explicit potential offline loss acknowledgment required",L+"recover_lost_device",{**recovery,"confirm":False},user="manager",deny=True,expected=["PermissionError"])
            call("replacement token cannot claim lost session",S+"open_reserved_count",lo,mobile="counter",deny=True,expected=["PermissionError"])
            rr={**lo,"expected_baseline_sha256":opened["baseline"]["sha256"]}
            call("retirement denied before independent release",S+"retirement_receipt",rr,mobile="counter",deny=True,expected=["PermissionError"])
            call("replacement reservation blocked before release",S+"open_reserved_count",{**lo,"session_id":str(uuid4())},mobile="counter",deny=True)
            from qcmc_logic.tests.physical_count_concurrent_recovery_acceptance import compete
            concurrent=compete(sites,ls,recovery,users["manager"],users["approver"] if finalized else users["manager"])
            checks.append({"test":"concurrent lost-device recovery with "+("different manager" if finalized else "same manager"),**concurrent})
            restored=call("independent lost-device recovery audit",L+"lost_device_preview",ls,user="manager")
            assert restored["audit"]["evidence"]["event_ids"]==[ev["event_id"]] and restored["audit_sha256"]==concurrent["audit_sha256"]
            assert call("exact lost-device release retry",L+"recover_lost_device",recovery,user="manager")["replayed"]
            call("conflicting recovery reason rejected",L+"recover_lost_device",{**recovery,"reason":"Changed reason"},user="manager",deny=True)
            call("revoked lost token rejected",S+"session_status",{**ls,"device_id":"http-counter"},mobile="lost",deny=True,expected=["AuthenticationError"])
            call("replacement cannot retrieve old session",S+"session_status",{**ls,"device_id":"http-counter"},mobile="counter",deny=True,expected=["PermissionError"])
            receipt=call("replacement obtains narrow retirement receipt",S+"retirement_receipt",rr,mobile="counter")
            assert receipt=={"protocol":"tracked-v2","site":"erp.qcstyro.local",**lo,"state":"Abandoned","reservation_state":"Released","recovery_sha256":concurrent["audit_sha256"],"retirement_authorized":True,"posting_authorized":False}
            assert call("retirement receipt exact retry",S+"retirement_receipt",rr,mobile="counter")==receipt
            call("wrong baseline retirement denied",S+"retirement_receipt",{**rr,"expected_baseline_sha256":"0"*64},mobile="counter",deny=True,expected=["PermissionError"])
            call("wrong original device label retirement denied",S+"retirement_receipt",{**rr,"device_id":"wrong"},mobile="counter",deny=True,expected=["PermissionError"])
            call("other account retirement denied",S+"retirement_receipt",rr,mobile="foreign",deny=True,expected=["PermissionError"])
            call("revoked token retirement denied",S+"retirement_receipt",rr,mobile="lost",deny=True,expected=["AuthenticationError"])
            assert call("saved opening retirement receipt without baseline",S+"retirement_receipt",lo,mobile="counter")==receipt
            with conn(sites):
                assert frappe.db.get_value(DOCTYPE,ls["session_id"],"device_session")==fresh["evidence"]["device_family"]
                assert frappe.db.get_value(reserved.DOCTYPE,ls["session_id"],"reservation_state")=="Released"
                assert frappe.db.get_value(journal.SESSION,ls["session_id"],"capture_state")=="Abandoned"
                assert frappe.db.count(journal.EVENT,{"capture_session":ls["session_id"]})==1
                assert frappe.db.exists(LOSS,ls["session_id"])
                assert not frappe.db.exists("QCMC PC V2 Tracked Publication",ls["session_id"])
                v=valuation(item,wh);assert v["quantity"]==3 and v["stock_value"]==30
            checks.append({"test":"lost device evidence retained and inventory unchanged; finalized="+str(finalized),"verified":True})
            lost_client.close()
        # Legacy reserved count has no family to revoke, but requires
        # the same independent explicit recovery and immutable audit.
        ls={"session_id":str(uuid4()),"warehouse":wh}
        with conn(sites):
            frappe.set_user(users["counter"])
            journal.open_capture(ls["session_id"],item,wh,"legacy-device",reserve_inventory=True)
            frappe.db.commit()
        legacy=call("legacy unbound reservation recovery preview",L+"lost_device_preview",ls,user="manager")
        assert legacy["can_recover"] and legacy["evidence"]["device_family"] is None
        result=call("legacy unbound reservation explicitly released",L+"recover_lost_device",{**ls,"expected_sha256":legacy["evidence_sha256"],"reason":"Verified pre-binding legacy count","confirm":True},user="manager")
        assert result["state"]=="Abandoned"
        with conn(sites):
            assert not frappe.db.exists(DOCTYPE,ls["session_id"])
            assert frappe.db.exists(LOSS,ls["session_id"])
        legacy_receipt=call("legacy recovered count retirement receipt",S+"retirement_receipt",{**ls,"item":item,"device_id":"legacy-device"},mobile="counter")
        assert legacy_receipt["recovery_sha256"]==result["audit_sha256"] and legacy_receipt["retirement_authorized"]
        call("unrecorded opening UUID cannot retire",S+"retirement_receipt",{"session_id":str(uuid4()),"warehouse":wh,"item":item,"device_id":"http-counter"},mobile="counter",deny=True,expected=["PermissionError"])
        # Replacement can open a fresh operational reservation after recovery.
        ns={"session_id":str(uuid4()),"warehouse":wh}
        new_count=call("replacement opens fresh reserved count",S+"open_reserved_count",{**ns,"item":item,"device_id":"http-counter"},mobile="counter")
        assert new_count["state"]=="Open" and new_count["reservation_state"]=="Active"
        call("replacement reservation fixture released",L+"release_without_posting",{**ns,"reason":"Private recovery fixture complete","confirm_discard_pending":True},user="manager")
        logout=resumed.post(base+"login_scan.logout",json={"mobile_token":tokens["counter"]},timeout=20)
        assert logout.status_code==200 and logout.json()["message"]["success"]
        with conn(sites):
            assert frappe.db.get_value("Mobile Device Session",families["counter"],"revoked")==1
        checks.append({"test":"real scanner logout revokes original family","http":200})
        call("revoked mobile session denied",S+"session_status",status,mobile="counter",deny=True,expected=["AuthenticationError"])
        call("generic abandonment is not independent lost device receipt even after revocation",S+"retirement_receipt",{**ns,"item":item,"device_id":"http-counter"},mobile="same_user_other_family",deny=True,expected=["PermissionError"])
        return {"fixture":item,"passed":len(checks),"checks":checks,"real_http":True,"real_authentication":True,"native_unknown_close_accepted":True,"routes":routes,"extended":{"fixtures":fixtures},"source_database_modified":False,"before":{"qty":3,"value":30},"after":{"qty":3,"value":30}}
    finally:
        server.shutdown();thread.join(5);server.server_close()

if __name__=="__main__":
    print(json.dumps(run(sys.argv[1]),default=str))