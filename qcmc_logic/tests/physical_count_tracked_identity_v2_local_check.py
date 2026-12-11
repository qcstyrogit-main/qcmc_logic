"""Native tracked receipts and fail-closed V2 start; local rollback only."""
from uuid import uuid4
from time import sleep
from unittest.mock import patch
import frappe
from frappe.utils import nowdate,nowtime
from qcmc_logic import physical_count_reservation_v2 as registry
from qcmc_logic import physical_count_lifecycle_v2 as lifecycle
from qcmc_logic import physical_count_baseline_v2 as baseline
from qcmc_logic.physical_count_tracked_identity_v2 import inspect

def run():
    if frappe.local.site!="erp.qcstyro.local" or registry._enabled():
        raise RuntimeError("Local disabled feature only")
    ref=frappe.get_doc("Stock Reconciliation","MAT-RECO-2026-00044")
    source=frappe.get_doc("Item","EIEHB1BL50")
    wh=ref.set_warehouse
    suffix=uuid4().hex[:10].upper()
    items=["PCV2-BATCH-"+suffix,"PCV2-SERIAL-"+suffix]
    serials=[items[1]+"-1",items[1]+"-2"]
    batch=items[0]+"-B1"
    receipts=[];parent=None;checks=[]
    try:
        for idx,item in enumerate(items):
            tracked={"has_batch_no":1} if idx==0 else {"has_serial_no":1}
            frappe.get_doc({"doctype":"Item","item_code":item,"item_name":item,"item_group":source.item_group,
                "stock_uom":source.stock_uom,"custom_inventory_group":source.custom_inventory_group,
                "is_stock_item":1,"valuation_method":"FIFO",**tracked}).insert(ignore_permissions=True)
            if idx==0:
                frappe.get_doc({"doctype":"Batch","batch_id":batch,"item":item}).insert(ignore_permissions=True)
            d=frappe.new_doc("Stock Entry")
            d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
            d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
            if d.meta.has_field("custom_storage_allocation_enabled"): d.custom_storage_allocation_enabled=0
            if d.meta.has_field("custom_wh_code"): d.custom_wh_code="PCOUNT"
            row={"item_code":item,"qty":3 if idx==0 else 2,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"t_warehouse":wh,"basic_rate":10,"set_basic_rate_manually":1,
                "expense_account":ref.expense_account,"cost_center":ref.cost_center,"use_serial_batch_fields":1}
            if idx==0: row["batch_no"]=batch
            else: row["serial_no"]="\n".join(serials)
            d.append("items",row)
            d.insert(ignore_permissions=True);receipts.append(d.name);d.submit()
            state=inspect(item,wh)
            assert not state["posting_authorized"] and not state["location_identity_verified"],state
            if idx==0:
                assert state["warehouse_qty"]==3 and state["identity_balances"]==[{"batch":batch,"serial":"","location":None,"quantity":3}],state
                checks.append("actual_native_batch_receipt_identity_verified")
            else:
                assert state["warehouse_qty"]==2 and {r["serial"] for r in state["identity_balances"]}==set(serials),state
                assert all(r["quantity"]==1 for r in state["identity_balances"])
                checks.append("actual_native_serial_receipt_identity_verified")
        from qcmc_logic.physical_count_tracked_location_v2 import inspect as ownership
        from frappe.utils import now_datetime
        locs=["B3GFAR2L1C10","B3GFAR2L1C11"]
        def allocate(item,receipt,parts,identities=None):
            d=frappe.get_doc("Stock Entry",receipt)
            a=frappe.new_doc("Storage Allocation")
            a.company,a.warehouse,a.status=ref.company,wh,"Completed"
            a.transaction_type="Stock Entry";a.posting_date,a.posting_time=nowdate(),nowtime();a.completed_at=now_datetime()
            total=sum(q for l,q in parts)
            a.append("items",{"item_code":item,"uom":source.stock_uom,"qty":total,"putaway_qty":total,"remaining_qty":0})
            import json
            for idx,(loc,q) in enumerate(parts):
                row=a.append("locations",{"item_code":item,"warehouse":wh,"source_doctype":"Stock Entry","source_document":receipt,
                    "source_row":d.items[0].name,"stock_uom":source.stock_uom,"actual_location":loc,"actual_qty":q,
                    "original_qty":q,"suggested_qty":q,"suggested_location":loc,"status":"VERIFIED","allocation_id":str(uuid4())})
                if identities is not None:row.custom_pcv2_identity_json=json.dumps(identities[idx])
            a.insert(ignore_permissions=True);a.submit()
            return a.name
        try:ownership(items[0],wh)
        except ValueError as exc:assert "complete exact-source" in str(exc)
        else:raise AssertionError("Unallocated tracked stock attributed")
        checks.append("actual_unallocated_receipt_not_inferred")
        a1=allocate(items[0],receipts[0],[(locs[0],1),(locs[1],2)])
        state=ownership(items[0],wh)
        assert state["location_identity_verified"] and not state["posting_authorized"]
        assert {(r["batch"],r["location"]):r["quantity"] for r in state["identity_balances"]}=={(batch,locs[0]):1,(batch,locs[1]):2}
        checks.append("actual_single_batch_split_location_attribution")
        frappe.db.savepoint("pcv2_ambiguous_serial")
        bad=allocate(items[1],receipts[1],[(locs[0],1),(locs[1],1)])
        try:ownership(items[1],wh)
        except ValueError as exc:assert "Ambiguous split" in str(exc),str(exc)
        else:raise AssertionError("Serial split guessed")
        frappe.db.rollback(save_point="pcv2_ambiguous_serial")
        checks.append("actual_ambiguous_serial_split_rejected")
        frappe.db.savepoint("pcv2_explicit_serial")
        explicit=allocate(items[1],receipts[1],[(locs[0],1),(locs[1],1)],[
            [{"batch":"","serial":serials[0],"quantity":1}],[{"batch":"","serial":serials[1],"quantity":1}]])
        state=ownership(items[1],wh)
        assert {(r["serial"],r["location"]):r["quantity"] for r in state["identity_balances"]}=={(serials[0],locs[0]):1,(serials[1],locs[1]):1}
        checks.append("actual_explicit_split_serial_allocation")
        row=frappe.get_doc("Storage Allocation",explicit).locations[1]
        frappe.db.set_value("Warehouse Allocation Location",row.name,"custom_pcv2_identity_json",__import__("json").dumps([{"batch":"","serial":serials[0],"quantity":1}]))
        try:ownership(items[1],wh)
        except ValueError as exc:assert "identity totals differ" in str(exc),str(exc)
        else:raise AssertionError("Duplicate serial attribution accepted")
        frappe.db.rollback(save_point="pcv2_explicit_serial")
        checks.append("actual_wrong_explicit_serial_attribution_rejected")
        a2=allocate(items[1],receipts[1],[(locs[0],2)])
        state=ownership(items[1],wh)
        assert {(r["serial"],r["location"]):r["quantity"] for r in state["identity_balances"]}=={(s,locs[0]):1 for s in serials}
        assert len(state["evidence_sha256"])==64
        checks.append("actual_complete_serial_bundle_location_attribution")
        # Verify historical, unlinked Location Transfer records. Current
        # scanner-generated Stock Entry-linked transfers remain unsupported.
        employee=frappe.db.get_value("Employee",{"status":"Active"},"name")
        assert employee,"Active Employee fixture required"
        sleep(1.1)
        moves=[]
        for sku,b,s in ((items[0],batch,""),(items[1],"",serials[0])):
            move=frappe.get_doc({"doctype":"Location Transfer","request_id":str(uuid4()),
                "company":ref.company,"warehouse":wh,"item_code":sku,"quantity":1,"uom":source.stock_uom,
                "source_location":locs[0],"target_location":locs[1],"batch_no":b,"serial_nos":s,
                "employee":employee,"erpnext_user":frappe.session.user,"transferred_at":now_datetime()})
            move.insert(ignore_permissions=True);move.submit();moves.append(move.name)
        state=ownership(items[0],wh)
        assert state["warehouse_qty"]==3 and state["identity_balances"]==[{"batch":batch,"serial":"","location":locs[1],"quantity":3}]
        state=ownership(items[1],wh)
        assert {(r["serial"],r["location"]):r["quantity"] for r in state["identity_balances"]}=={(serials[0],locs[1]):1,(serials[1],locs[0]):1}
        checks.append("actual_legacy_location_transfer_identity_replay")
        frappe.db.savepoint("pcv2_bad_transfer")
        frappe.get_doc("Location Transfer",moves[1]).cancel()
        try:ownership(items[1],wh)
        except ValueError as exc:assert "changed tracked location transfer" in str(exc),str(exc)
        else:raise AssertionError("Changed transfer silently accepted")
        frappe.db.rollback(save_point="pcv2_bad_transfer")
        checks.append("actual_cancelled_transfer_fails_closed")
        # Native dimensional receipt followed by the current scanner transfer
        # document builders. No stock is fabricated with direct SQL.
        from qcmc_logic.api.location_transfer import _stock_entry_for_transfer,_location_transfer_ledger
        from decimal import Decimal
        from types import SimpleNamespace
        native_moves=[]
        for sku,b,s in ((items[0],batch,""),(items[1],"",items[1]+"-3")):
            d=frappe.new_doc("Stock Entry")
            d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
            d.posting_date,d.posting_time=nowdate(),nowtime()
            d.apply_putaway_rule=0
            if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
            if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
            d.append("items",{"item_code":sku,"qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"t_warehouse":wh,"location":locs[0],"to_location":locs[0],"basic_rate":10,
                "set_basic_rate_manually":1,"expense_account":ref.expense_account,"cost_center":ref.cost_center,
                "use_serial_batch_fields":1,"batch_no":b,"serial_no":s})
            d.insert(ignore_permissions=True);receipts.append(d.name);d.submit()
            if not frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":d.name,"is_cancelled":0},"location"):
                allocate(sku,d.name,[(locs[0],1)])
            sleep(1.1)
            state=ownership(sku,wh)
            src=frappe.get_doc("Storage Location",locs[0]);dst=frappe.get_doc("Storage Location",locs[1])
            item=frappe.get_doc("Item",sku)
            request=str(uuid4())
            entry=_stock_entry_for_transfer(item,src,dst,Decimal(1),b,[s] if s else [],"pcv2-test",request)
            receipts.append(entry.name)
            ledger=_location_transfer_ledger(item,src,dst,Decimal(1),b,[s] if s else [],"pcv2-test",request,frappe.session.user,SimpleNamespace(name=employee),entry.name)
            native_moves.append(ledger.name)
            state=ownership(sku,wh)
            assert state["warehouse_qty"]==(4 if b else 3),state
            if b:assert state["identity_balances"]==[{"batch":batch,"serial":"","location":locs[1],"quantity":4}],state
            else:assert {(r["serial"],r["location"]) for r in state["identity_balances"]}=={(serials[0],locs[1]),(serials[1],locs[0]),(s,locs[1])},state
        checks.append("actual_native_linked_batch_and_serial_transfer_replayed_once")
        picks=[]
        sleep(1.1)
        for sku,b,s in ((items[0],batch,""),(items[1],"",items[1]+"-3")):
            pick=frappe.new_doc("Pick List")
            pick.company,pick.purpose,pick.parent_warehouse=ref.company,"Material Issue",wh
            pick.pick_manually=1
            pick.use_serial_batch_fields=1
            pick.append("locations",{"item_code":sku,"warehouse":wh,"location":locs[1],
                "qty":1,"stock_qty":1,"picked_qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"batch_no":b,"serial_no":s,"use_serial_batch_fields":1})
            pick.insert(ignore_permissions=True);pick.submit();picks.append(pick.name)
            issue=frappe.new_doc("Stock Entry")
            issue.company,issue.purpose,issue.stock_entry_type=ref.company,"Material Issue","Material Issue"
            issue.posting_date,issue.posting_time=nowdate(),nowtime()
            issue.pick_list=pick.name;issue.from_warehouse=wh
            if issue.meta.has_field("custom_wh_code"):issue.custom_wh_code="PCOUNT"
            issue.append("items",{"item_code":sku,"qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"s_warehouse":wh,"location":locs[1],"expense_account":ref.expense_account,
                "cost_center":ref.cost_center,"use_serial_batch_fields":1,"batch_no":b,"serial_no":s})
            issue.insert(ignore_permissions=True);receipts.append(issue.name);issue.submit()
            state=ownership(sku,wh)
            if b:assert state["warehouse_qty"]==3 and state["identity_balances"]==[{"batch":batch,"serial":"","location":locs[1],"quantity":3}],state
            else:assert state["warehouse_qty"]==2 and {(r["serial"],r["location"]) for r in state["identity_balances"]}=={(serials[0],locs[1]),(serials[1],locs[0])},state
        checks.append("actual_tracked_single_location_material_issues")
        from qcmc_logic.physical_count_tracked_capture_v2 import inspect_baseline,replay,verify_current
        base=inspect_baseline(items[1],wh)
        assert verify_current(base)
        assert len(base["payload"]["rows"])==2
        def event(serial,loc,q,previous,action="ADD",reason=""):
            return {"event_id":str(uuid4()),"baseline_sha256":base["sha256"],"item":items[1],"warehouse":wh,
                "location":loc,"batch":"","serial":serial,"uom":source.stock_uom,"quantity":q,
                "expected_previous":previous,"action":action,"reason":reason}
        first=event(serials[0],locs[1],"1","0")
        missing=event(serials[1],locs[0],"0","0","RECOUNT","Synthetic not found")
        result=replay(base,[first,first,missing],active_locations=set(locs))
        assert result["outcomes"][1]["replayed"] and result["missing_count"]==0
        assert {r["serial"]:r["variance"] for r in result["details"]}=={serials[0]:"0",serials[1]:"-1"}
        assert not result["posting_authorized"]
        try:replay(base,[first,event(serials[0],locs[0],"1","0")],active_locations=set(locs))
        except ValueError as exc:assert "another location" in str(exc)
        else:raise AssertionError("Cross-location serial duplication accepted")
        checks.append("actual_native_serial_baseline_and_identity_capture")
        batch_base=inspect_baseline(items[0],wh)
        batch_row=batch_base["payload"]["rows"][0]
        assert batch_row["batch"]==batch and batch_row["quantity"]=="3"
        r=replay(batch_base,[{"event_id":str(uuid4()),"baseline_sha256":batch_base["sha256"],
            "item":items[0],"warehouse":wh,"location":locs[1],"batch":batch,"serial":"",
            "uom":source.stock_uom,"quantity":"2","expected_previous":"0","action":"ADD","reason":""}],active_locations=set(locs))
        assert r["details"][0]["variance"]=="-1"
        checks.append("actual_native_batch_baseline_and_count_variance")
        frappe.db.savepoint("pcv2_capture_stale")
        a=frappe.get_doc("Storage Allocation",a2)
        frappe.db.set_value("Warehouse Allocation Location",a.locations[0].name,"custom_pcv2_identity_json",
            __import__("json").dumps([{"batch":"","serial":s,"quantity":1} for s in serials]))
        try:verify_current(base)
        except ValueError as exc:assert "evidence changed" in str(exc)
        else:raise AssertionError("Changed source evidence accepted")
        frappe.db.rollback(save_point="pcv2_capture_stale")
        assert verify_current(base)
        checks.append("actual_source_evidence_change_invalidates_baseline")
        from qcmc_logic import physical_count_tracked_journal_v2 as tracked
        from qcmc_logic.api import physical_count_tracked_scanner_v2 as tracked_api
        sid=str(uuid4())
        from qcmc_logic.api.mobile_auth import issue_device_token
        token_fixture=issue_device_token(frappe.session.user,device_id="synthetic-test-family")
        family_fixture=frappe._dict(name=token_fixture.device_session,user=frappe.session.user)
        with patch.object(tracked,"enabled",return_value=True),patch.object(tracked_api,"enabled",return_value=True),patch.object(registry,"_enabled",return_value=True),patch.object(tracked_api,"_auth",return_value=family_fixture):
            opened=tracked_api.open_count(sid,items[1],wh,"synthetic-device")
            assert opened["baseline"]==base and opened["state"]=="Open"
            assert tracked_api.open_count(sid,items[1],wh,"synthetic-device")==opened
            try:tracked_api.open_count(str(uuid4()),items[1],wh,"different-device")
            except ValueError:pass
            else:raise AssertionError("Overlapping session accepted")
            checks.append("tracked_journal_open_retry_and_single_scope")
            ack=tracked_api.sync(sid,wh,[first])
            assert ack["event_count"]==1 and not ack["outcomes"][0]["replayed"]
            assert tracked_api.sync(sid,wh,[first])["outcomes"][0]["replayed"]
            try:tracked_api.sync(sid,wh,[event(serials[0],locs[0],"1","0")])
            except ValueError:pass
            else:raise AssertionError("Duplicate serial accepted")
            assert frappe.db.count(tracked.EVENT,{"capture_session":sid})==1
            checks.append("tracked_journal_atomic_sync_and_idempotency")
            try:tracked_api.finalize(sid,wh,[first["event_id"]],0)
            except ValueError:pass
            else:raise AssertionError("Incomplete tracked count sealed")
            tracked_api.sync(sid,wh,[missing])
            manifest=[first["event_id"],missing["event_id"]]
            assert not tracked_api.finalize(sid,wh,manifest,0)["replayed"]
            assert tracked_api.finalize(sid,wh,manifest,0)["replayed"]
            try:tracked_api.sync(sid,wh,[first])
            except ValueError:pass
            else:raise AssertionError("Sealed tracked session accepted late events")
            checks.append("tracked_journal_complete_manifest_and_sealed_retry")
            try:tracked_api.review(sid,wh)
            except frappe.PermissionError:pass
            else:raise AssertionError("Self review accepted")
            with patch.object(tracked,"_access",return_value="synthetic-independent-reviewer"):
                result=tracked_api.review(sid,wh)
                assert result["baseline_current"] and result["event_count"]==2 and not result["posting_authorized"]
            checks.append("tracked_journal_independent_review")
            from qcmc_logic.api import physical_count_tracked_review_v2 as desk_review
            from qcmc_logic import physical_count_tracked_review_v2 as review_service
            try:desk_review.review(sid,wh)
            except frappe.PermissionError:pass
            else:raise AssertionError("Counter opened own Cost Accounting review")
            with patch.object(tracked,"_access",return_value="Administrator" if frappe.session.user!="Administrator" else frappe.db.get_value("User",{"enabled":1,"name":["not in",["Administrator","Guest"]]},"name")):
                result=desk_review.review(sid,wh)
                assert result["plan"]["shortage_qty"]=="1" and result["review_status"]=="Pending"
                valuations=result["plan"]["valuation_preview"]["identities"]
                assert next(v for v in valuations if v["serial"]==serials[1])["contract"]["value_delta"]==-10
                digest=result["plan_digest"]
                decision=str(uuid4())
                assert not desk_review.decide(sid,wh,decision,digest,"Reviewed","Synthetic independent review")["replayed"]
                assert desk_review.decide(sid,wh,decision,digest,"Reviewed","Synthetic independent review")["replayed"]
                assert desk_review.review(sid,wh)["review_status"]=="Reviewed"
                checks.append("tracked_review_identity_plan_and_decision_retry")
                changes=[{"batch":"","serial":serials[1],"location":locs[1],"expected":None,"corrected":"1"}]
                cid=str(uuid4())
                assert not desk_review.correct(sid,wh,cid,digest,changes,"Synthetic missed serial found at different location")["replayed"]
                assert desk_review.correct(sid,wh,cid,digest,changes,"Synthetic missed serial found at different location")["replayed"]
                result=desk_review.review(sid,wh)
                assert result["review_status"]=="Stale" and result["plan"]["shortage_qty"]=="0" and result["plan"]["redistribution_qty"]=="1"
                assert next(r for r in result["details"] if r["serial"]==serials[1] and r["location"]==locs[0])["original"]=="0"
                assert frappe.db.count(tracked.EVENT,{"capture_session":sid})==2
                try:desk_review.decide(sid,wh,str(uuid4()),digest,"Reviewed","Old preview")
                except ValueError:pass
                else:raise AssertionError("Stale review digest accepted")
                checks.append("tracked_review_preserves_original_and_invalidates_prior_decision")
                try:desk_review.correct(sid,wh,str(uuid4()),result["plan_digest"],[{"batch":"","serial":serials[1],"location":locs[0],"expected":"0","corrected":"1"}],"Duplicate serial")
                except ValueError as exc:assert "Duplicate corrected" in str(exc)
                else:raise AssertionError("Duplicate correction accepted")
                assert frappe.db.count(review_service.CORRECTION,{"capture_session":sid})==1
                assert ownership(items[1],wh)["warehouse_qty"]==2
                checks.append("tracked_review_duplicate_correction_blocked_without_stock_writes")
            stale_id=str(uuid4())
            tracked_api.open_count(stale_id,items[1],wh,"synthetic-device")
            with patch.object(tracked,"check_warehouse_access",return_value=False):
                try:tracked_api.sync(stale_id,wh,[first])
                except frappe.PermissionError:pass
                else:raise AssertionError("Unauthorized warehouse capture accepted")
            with patch.object(tracked,"_access",return_value="different-counter"):
                try:tracked_api.sync(stale_id,wh,[first])
                except frappe.PermissionError:pass
                else:raise AssertionError("Foreign tracked session accepted")
            frappe.db.savepoint("pcv2_stale_journal")
            frappe.db.set_value("Warehouse Allocation Location",a.locations[0].name,"custom_pcv2_identity_json",
                __import__("json").dumps([{"batch":"","serial":s,"quantity":1} for s in serials]))
            try:tracked_api.sync(stale_id,wh,[{**first,"event_id":str(uuid4())}])
            except ValueError as exc:assert "evidence changed" in str(exc),str(exc)
            else:raise AssertionError("Stale tracked baseline accepted")
            frappe.db.rollback(save_point="pcv2_stale_journal")
            assert not frappe.db.exists(tracked.EVENT,{"capture_session":stale_id})
            assert tracked_api.abandon(stale_id,wh,"Synthetic stale capture")["state"]=="Abandoned"
            checks.append("tracked_journal_warehouse_owner_stale_and_abandon_guards")
            from qcmc_logic import physical_count_tracked_reservation_v2 as reserved
            from qcmc_logic import physical_count_movement_guard_v2 as guard
            from qcmc_logic.api.physical_count_tracked_recovery_v2 import release_without_posting
            from qcmc_logic.physical_count_scope_v2 import CountScope,Mode,Selector
            rid=str(uuid4())
            with patch.object(reserved,"enabled",return_value=True):
                diag=str(uuid4())
                assert tracked_api.open_count(diag,items[0],wh,"diagnostic-device")["reservation_state"] is None
                assert not frappe.db.exists(reserved.DOCTYPE,diag)
                try:tracked_api.open_reserved_count(diag,items[0],wh,"diagnostic-device")
                except ValueError:pass
                else:raise AssertionError("Diagnostic session silently promoted")
                tracked_api.abandon(diag,wh,"Synthetic diagnostic ended")
                assert tracked_api.open_reserved_count(rid,items[1],wh,"reserved-device")["reservation_state"]=="Active"
                assert tracked_api.open_reserved_count(rid,items[1],wh,"reserved-device")["state"]=="Open"
                try:tracked_api.open_count(rid,items[1],wh,"reserved-device")
                except ValueError:pass
                else:raise AssertionError("Reserved mode silently downgraded")
            assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
            assert registry.movement_conflicts(wh,items[1])==["Tracked:"+rid]
            assert not registry.movement_conflicts(wh,items[0])
            assert registry._conflicts_locked(CountScope(wh,Mode.FULL))==["Tracked:"+rid]
            assert registry._conflicts_locked(CountScope(wh,Mode.PARTIAL,(Selector(items[1],locs[0]),)))==["Tracked:"+rid]
            checks.append("tracked_reservation_scope_and_exact_retry")
            try:tracked_api.abandon(rid,wh,"Counter tries release")
            except frappe.PermissionError:pass
            else:raise AssertionError("Counter released operational reservation")
            # Actual native receipt submission must fail; no ledger change.
            sleep(1.1)
            blocked=frappe.new_doc("Stock Entry")
            blocked.company,blocked.purpose,blocked.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
            blocked.posting_date,blocked.posting_time=nowdate(),nowtime();blocked.apply_putaway_rule=0
            if blocked.meta.has_field("custom_storage_allocation_enabled"):blocked.custom_storage_allocation_enabled=0
            if blocked.meta.has_field("custom_wh_code"):blocked.custom_wh_code="PCOUNT"
            blocked.append("items",{"item_code":items[1],"qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                "conversion_factor":1,"t_warehouse":wh,"basic_rate":10,"set_basic_rate_manually":1,
                "expense_account":ref.expense_account,"cost_center":ref.cost_center,"use_serial_batch_fields":1,
                "serial_no":items[1]+"-BLOCKED"})
            frappe.db.savepoint("pcv2_reserved_native")
            blocked.insert(ignore_permissions=True)
            try:blocked.submit()
            except frappe.ValidationError as exc:assert "reserved by Physical Count" in str(exc),str(exc)
            else:raise AssertionError("Reserved native receipt accepted")
            assert not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":blocked.name})
            frappe.db.rollback(save_point="pcv2_reserved_native")
            checks.append("tracked_reservation_actual_native_receipt_blocked")
            tracked_api.sync(rid,wh,[{**first,"event_id":str(uuid4())},{**missing,"event_id":str(uuid4())}])
            ids=[e["event_id"] for e in tracked._events(tracked._row(rid,wh))]
            tracked_api.finalize(rid,wh,ids,0)
            assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
            checks.append("tracked_reservation_retained_after_finalization")
            from qcmc_logic import physical_count_tracked_close_rehearsal_v2 as closing
            expense=frappe.db.get_value("Account",{"company":ref.company,"root_type":"Expense","is_group":0,"disabled":0},"name")
            center=frappe.db.get_value("Cost Center",{"company":ref.company,"is_group":0,"disabled":0},"name")
            assert expense and center
            reviewer=frappe.db.get_value("User",{"enabled":1,"name":["not in",[frappe.session.user,"Guest"]]},"name")
            assert reviewer
            with patch.object(tracked,"_access",return_value=reviewer):
                r=desk_review.review(rid,wh)
                digest=r["plan_digest"]
                try:closing.rehearse(rid,wh,digest,expense,center)
                except ValueError as exc:assert "independently reviewed" in str(exc),str(exc)
                else:raise AssertionError("Unreviewed closing accepted")
                desk_review.decide(rid,wh,str(uuid4()),digest,"Reviewed","Synthetic verified shortage")
                try:closing.rehearse(rid,wh,"0"*64,expense,center)
                except ValueError as exc:assert "independently reviewed" in str(exc),str(exc)
                else:raise AssertionError("Stale closing accepted")
                checks.append("tracked_shortage_close_requires_current_review")
                from qcmc_logic import physical_count_tracked_redistribution_v2 as redistribution
                frappe.db.savepoint("pcv2_relocation_test")
                try:
                    desk_review.correct(rid,wh,str(uuid4()),digest,[{"batch":"","serial":serials[1],"location":locs[1],"expected":None,"corrected":"1"}],"Synthetic serial found at another location")
                    rr=desk_review.review(rid,wh)
                    desk_review.decide(rid,wh,str(uuid4()),rr["plan_digest"],"Reviewed","Synthetic relocation")
                    sleep(1.1)
                    with patch.object(redistribution,"active_employee",return_value=SimpleNamespace(name=employee)):
                        result=redistribution.rehearse(rid,wh,rr["plan_digest"])
                        assert result["warehouse_qty"]==2 and result["stock_value"]==20
                        assert result["native_cancellation_verified"] and result["rollback_only"]
                        assert len(result["native_transfers"])==1
                        assert all(not frappe.db.exists("Stock Entry",v["stock_entry"]) and not frappe.db.exists("Location Transfer",v["location_transfer"]) for v in result["native_transfers"])
                        checks.append("actual_reviewed_serial_location_only_redistribution")
                        sleep(1.1)
                        try:redistribution.rehearse(rid,wh,rr["plan_digest"],fail_after_transfer=True)
                        except RuntimeError as exc:assert "Injected tracked redistribution failure" in str(exc)
                        else:raise AssertionError("Injected redistribution failure accepted")
                        assert ownership(items[1],wh)["warehouse_qty"]==2
                        assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
                        checks.append("tracked_redistribution_failure_rollback")
                        from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
                        from qcmc_logic import physical_count_tracked_publication_v2 as pub
                        from qcmc_logic import physical_count_tracked_operational_v2 as op
                        from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity as scan_qty,_get_physical_location_balances as report_qty
                        from qcmc_logic.overrides.pick_list import get_location_balances as pick_qty
                        from qcmc_logic.warehouse_capacity import get_physical_quantities as capacity_qty
                        from qcmc_logic.api.location_transfer import _source_balance as transfer_qty
                        def relocation_readers(restored):
                            expected={locs[0]:1,locs[1]:1} if restored else {locs[1]:2}
                            assert op.locations(op.read(items[1],wh))==expected
                            assert {r.location:r.available_qty for r in pick_qty(items[1],wh)}==expected
                            assert {l:q for (i,l,u),q in capacity_qty(wh).items() if i==items[1]}==expected
                            assert {r.location:r.quantity for r in report_qty(wh) if r.item_code==items[1]}==expected
                            for l in locs:
                                for serial in serials:
                                    q=int(l==(locs[0] if restored and serial==serials[1] else locs[1]))
                                    assert scan_qty(items[1],wh,l,serial_no=serial)==q
                                    assert transfer_qty(frappe.get_doc("Item",items[1]),wh,frappe.get_doc("Storage Location",l),serials=[serial])==q
                        with patch.object(persistent,"enabled",return_value=True):
                            sleep(1.1)
                            try:redistribution._execute(rid,wh,rr["plan_digest"],persistent=True,fail_after_release=True)
                            except RuntimeError as exc:assert "Injected redistribution release failure" in str(exc)
                            else:raise AssertionError("Injected redistribution release accepted")
                            assert not frappe.db.exists(pub.PUBLICATION,rid)
                            assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
                            checks.append("persistent_redistribution_release_failure_rollback")
                            sleep(1.1)
                            closed=persistent.close_redistribution_local(rid,wh,rr["plan_digest"])
                            sha=closed["publication_sha256"]
                            assert closed["state"]=="Closed" and closed["reservation_released"]
                            relocation_readers(False)
                            assert persistent.close_redistribution_local(rid,wh,rr["plan_digest"])["replayed"]
                            with patch.object(registry,"_enabled",return_value=False):
                                relocation_readers(False)
                                for native_ref in closed["native_vouchers"]:
                                    for dt,k in (("Stock Entry","voucher"),("Location Transfer","location_transfer")):
                                        try:pub.guard_native_cancel(frappe.get_doc(dt,native_ref[k]),"before_cancel")
                                        except frappe.ValidationError:pass
                                        else:raise AssertionError("Unprotected redistribution voucher")
                            checks.append("persistent_serial_redistribution_readers_release_retry_and_guard")
                            try:persistent.cancel_local(rid,wh,sha,"Synthetic relocation failure",fail_after_reverse=True)
                            except RuntimeError as exc:assert "Injected persistent tracked reversal failure" in str(exc)
                            else:raise AssertionError("Injected relocation reversal accepted")
                            relocation_readers(False)
                            assert not frappe.db.exists(pub.RESTORATION,rid)
                            checks.append("persistent_redistribution_reversal_failure_rollback")
                            cancelled=persistent.cancel_local(rid,wh,sha,"Synthetic relocation cancellation")
                            assert cancelled["state"]=="Cancelled"
                            relocation_readers(True)
                            assert persistent.cancel_local(rid,wh,sha,"Synthetic relocation cancellation")["replayed"]
                            assert pub.excluded_allocations(items[1],wh,transfers=True)=={closed["native_vouchers"][0]["location_transfer"]}
                            frappe.db.savepoint("pcv2_missing_transfer_restoration")
                            try:
                                frappe.db.delete(pub.RESTORATION,{"name":rid})
                                try:ownership(items[1],wh)
                                except ValueError:pass
                                else:raise AssertionError("Unaudited cancelled transfer ignored")
                            finally:frappe.db.rollback(save_point="pcv2_missing_transfer_restoration")
                            relocation_readers(True)
                            checks.append("persistent_serial_redistribution_restoration_and_missing_audit_guard")
                finally:frappe.db.rollback(save_point="pcv2_relocation_test")
                sleep(1.1)
                from qcmc_logic import physical_count_tracked_publication_v2 as pub
                from qcmc_logic import physical_count_tracked_operational_v2 as op
                from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity as scan_qty,_get_physical_location_balances as report_qty
                from qcmc_logic.overrides.pick_list import get_location_balances as pick_qty
                from qcmc_logic.warehouse_capacity import get_physical_quantities as capacity_qty
                from qcmc_logic.api.location_transfer import _source_balance as transfer_qty
                def serial_readers(restored):
                    expected={locs[1]:1,**({locs[0]:1} if restored else {})}
                    assert op.locations(op.read(items[1],wh))==expected
                    assert {r.location:r.available_qty for r in pick_qty(items[1],wh)}==expected
                    assert {l:q for (i,l,u),q in capacity_qty(wh).items() if i==items[1]}==expected
                    assert {r.location:r.quantity for r in report_qty(wh) if r.item_code==items[1]}==expected
                    for l in locs:
                        for serial in serials:
                            q=int((serial==serials[0] and l==locs[1]) or (restored and serial==serials[1] and l==locs[0]))
                            assert scan_qty(items[1],wh,l,serial_no=serial)==q
                            assert transfer_qty(frappe.get_doc("Item",items[1]),wh,frappe.get_doc("Storage Location",l),serials=[serial])==q
                def published_shortage(session_id):
                    serial_readers(False)
                    p,_=pub._load(pub.PUBLICATION,session_id)
                    with patch.object(registry,"_enabled",return_value=False):
                        serial_readers(False)
                        for ref in p["issues"]:
                            for dt,k in (("Stock Entry","voucher"),("Pick List","pick")):
                                d=frappe.get_doc(dt,ref["footprint"][k])
                                try:pub.guard_native_cancel(d,"before_cancel")
                                except frappe.ValidationError as exc:assert "controlled cancellation" in str(exc)
                                else:raise AssertionError("Published voucher cancellation guard bypassed")
                    checks.append("serial_shortage_publication_all_five_readers_and_cancel_guard")
                def restored_shortage(session_id):
                    serial_readers(True)
                    assert pub.read(session_id)["state"]=="Restored"
                    checks.append("serial_shortage_restoration_all_five_readers")
                r=closing.rehearse(rid,wh,digest,expense,center,after_publication=published_shortage,after_restore=restored_shortage)
                assert r["publication_verified"] and r["restoration_verified"]
                assert not frappe.db.exists(pub.PUBLICATION,rid) and not frappe.db.exists(pub.RESTORATION,rid)
                assert r["original_value"]==20 and r["adjusted_value"]==10 and r["restored_value"]==20,r
                assert len(r["native_vouchers"])==1 and r["rollback_only"] and not r["reservation_released"]
                assert all(not frappe.db.exists("Stock Entry",v["voucher"]) and not frappe.db.exists("Pick List",v["pick_list"]) for v in r["native_vouchers"])
                assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
                assert ownership(items[1],wh)["warehouse_qty"]==2
                checks.append("actual_reserved_serial_shortage_rehearsal_and_reversal")
                sleep(1.1)
                try:closing.rehearse(rid,wh,digest,expense,center,fail_after_post=True)
                except RuntimeError as exc:assert "Injected tracked post failure" in str(exc)
                else:raise AssertionError("Injected close failure accepted")
                assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
                assert ownership(items[1],wh)["warehouse_qty"]==2
                assert desk_review.review(rid,wh)["plan_digest"]==digest
                checks.append("tracked_shortage_failure_rolls_back_and_preserves_reservation")
                sleep(1.1)
                try:closing.rehearse(rid,wh,digest,expense,center,fail_after_publication=True)
                except RuntimeError as exc:assert "Injected tracked shortage publication failure" in str(exc)
                else:raise AssertionError("Injected shortage publication failure accepted")
                assert not frappe.db.exists(pub.PUBLICATION,rid) and not frappe.db.exists(pub.RESTORATION,rid)
                assert ownership(items[1],wh)["warehouse_qty"]==2
                assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
                checks.append("tracked_shortage_publication_failure_rolls_back")
                from qcmc_logic import physical_count_tracked_persistent_v2 as persistent
                assert not persistent.enabled()
                try:persistent.close_local(rid,wh,digest,expense,center)
                except frappe.PermissionError:pass
                else:raise AssertionError("Disabled persistent closing accepted")
                checks.append("tracked_persistent_close_default_off")
                frappe.db.savepoint("pcv2_persistent_shortage_test")
                try:
                    with patch.object(persistent,"enabled",return_value=True):
                        sleep(1.1)
                        try:closing._execute(rid,wh,digest,expense,center,persistent=True,fail_after_release=True)
                        except RuntimeError as exc:assert "Injected tracked release failure" in str(exc)
                        else:raise AssertionError("Injected release failure accepted")
                        assert not frappe.db.exists(pub.PUBLICATION,rid)
                        assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
                        assert ownership(items[1],wh)["warehouse_qty"]==2
                        checks.append("tracked_persistent_release_failure_atomic_rollback")
                        sleep(1.1)
                        closed=persistent.close_local(rid,wh,digest,expense,center)
                        sha=closed["publication_sha256"]
                        assert closed["state"]=="Closed" and not closed["rollback_only"] and closed["reservation_released"]
                        assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Released"
                        guard.enforce_touches({(wh,items[1],None)})
                        serial_readers(False)
                        retry=persistent.close_local(rid,wh,digest,expense,center)
                        assert retry["replayed"] and retry["native_vouchers"]==closed["native_vouchers"]
                        try:persistent.close_local(rid,wh,"0"*64,expense,center)
                        except ValueError:pass
                        else:raise AssertionError("Conflicting close retry accepted")
                        checks.append("tracked_persistent_close_releases_and_exact_retry")
                        frappe.db.savepoint("pcv2_persistent_release_tamper")
                        try:
                            frappe.db.set_value(reserved.DOCTYPE,rid,"release_reason","Invalid release")
                            try:op.read(items[1],wh)
                            except ValueError as exc:assert "reservation release mismatch" in str(exc),str(exc)
                            else:raise AssertionError("Reader accepted altered reservation release")
                        finally:frappe.db.rollback(save_point="pcv2_persistent_release_tamper")
                        serial_readers(False)
                        checks.append("tracked_persistent_readers_require_matching_reservation_release")
                        frappe.db.savepoint("pcv2_persistent_dependency")
                        try:
                            sleep(1.1)
                            src=frappe.get_doc("Storage Location",locs[1]);dst=frappe.get_doc("Storage Location",locs[0])
                            sku=frappe.get_doc("Item",items[1]);request=str(uuid4())
                            entry=_stock_entry_for_transfer(sku,src,dst,Decimal(1),"",[serials[0]],"pcv2-test",request)
                            lt=_location_transfer_ledger(sku,src,dst,Decimal(1),"",[serials[0]],"pcv2-test",request,frappe.session.user,SimpleNamespace(name=employee),entry.name)
                            assert op.locations(op.read(items[1],wh))=={locs[0]:1}
                            try:persistent.cancel_local(rid,wh,sha,"Synthetic dependency check")
                            except ValueError as exc:assert "Subsequent inventory movements" in str(exc),str(exc)
                            else:raise AssertionError("Cancellation with later movement accepted")
                            checks.append("tracked_persistent_cancel_blocks_actual_later_transfer")
                        finally:frappe.db.rollback(save_point="pcv2_persistent_dependency")
                        try:persistent.cancel_local(rid,wh,sha,"Synthetic failure",fail_after_reverse=True)
                        except RuntimeError as exc:assert "Injected persistent tracked reversal failure" in str(exc)
                        else:raise AssertionError("Injected reversal failure accepted")
                        serial_readers(False)
                        assert not frappe.db.exists(pub.RESTORATION,rid)
                        assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Released"
                        checks.append("tracked_persistent_cancel_failure_restores_closed_state")
                        cancelled=persistent.cancel_local(rid,wh,sha,"Synthetic controlled cancellation")
                        assert cancelled["state"]=="Cancelled" and not cancelled["replayed"]
                        serial_readers(True)
                        assert persistent.cancel_local(rid,wh,sha,"Synthetic controlled cancellation")["replayed"]
                        try:persistent.cancel_local(rid,wh,sha,"Changed reason")
                        except ValueError:pass
                        else:raise AssertionError("Conflicting cancellation retry accepted")
                        try:persistent.close_local(rid,wh,digest,expense,center)
                        except ValueError:pass
                        else:raise AssertionError("Cancelled close reposted")
                        checks.append("tracked_persistent_cancel_restores_and_exact_retry")
                finally:frappe.db.rollback(save_point="pcv2_persistent_shortage_test")
                assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Active"
                assert not frappe.db.exists(pub.PUBLICATION,rid) and not frappe.db.exists(pub.RESTORATION,rid)
            with patch.object(registry,"_enabled",return_value=False),patch.object(reserved,"enabled",return_value=False):
                try:guard.enforce_touches({(wh,items[1],None)})
                except frappe.ValidationError:pass
                else:raise AssertionError("Disabled flag unlocked reserved inventory")
                guard.enforce_touches({(wh,items[0],None)})
                reviewer=frappe.db.get_value("User",{"enabled":1,"name":["not in",[frappe.session.user,"Guest"]]},"name")
                assert reviewer
                with patch.object(tracked,"_actor",return_value=reviewer):
                    try:release_without_posting(rid,wh,"Synthetic discard",False)
                    except ValueError:pass
                    else:raise AssertionError("Missing acknowledgment accepted")
                    with patch.object(tracked,"check_warehouse_access",return_value=False):
                        try:release_without_posting(rid,wh,"Synthetic discard",True)
                        except frappe.PermissionError:pass
                        else:raise AssertionError("Unauthorized recovery accepted")
                    assert not release_without_posting(rid,wh,"Synthetic discard",True)["replayed"]
                    assert release_without_posting(rid,wh,"Synthetic discard",True)["replayed"]
                guard.enforce_touches({(wh,items[1],None)})
            assert frappe.db.get_value(reserved.DOCTYPE,rid,"reservation_state")=="Released"
            assert frappe.db.count(tracked.EVENT,{"capture_session":rid})==2
            checks.append("tracked_flag_disable_fail_closed_and_manager_recovery")
            batch_rid=str(uuid4())
            with patch.object(reserved,"enabled",return_value=True):
                batch_session=tracked_api.open_reserved_count(batch_rid,items[0],wh,"reserved-batch-device")
            batch_base=batch_session["baseline"]
            assert len(batch_base["payload"]["rows"])==1
            row=batch_base["payload"]["rows"][0]
            be={"event_id":str(uuid4()),"baseline_sha256":batch_base["sha256"],"item":items[0],"warehouse":wh,
                "location":row["location"],"batch":batch,"serial":"","uom":source.stock_uom,"quantity":"2",
                "expected_previous":"0","action":"ADD","reason":""}
            tracked_api.sync(batch_rid,wh,[be])
            tracked_api.finalize(batch_rid,wh,[be["event_id"]],0)
            with patch.object(tracked,"_access",return_value=reviewer):
                r=desk_review.review(batch_rid,wh);digest=r["plan_digest"]
                desk_review.decide(batch_rid,wh,str(uuid4()),digest,"Reviewed","Synthetic batch shortage")
                sleep(1.1)
                r=closing.rehearse(batch_rid,wh,digest,expense,center)
                assert r["original_value"]==30 and r["adjusted_value"]==20 and r["restored_value"]==30,r
                assert len(r["native_vouchers"])==1 and r["rollback_only"] and not r["reservation_released"]
                assert all(not frappe.db.exists("Stock Entry",v["voucher"]) and not frappe.db.exists("GL Entry",{"voucher_no":v["voucher"]}) for v in r["native_vouchers"])
                assert ownership(items[0],wh)["warehouse_qty"]==3
                assert frappe.db.get_value(reserved.DOCTYPE,batch_rid,"reservation_state")=="Active"
                checks.append("actual_reserved_batch_shortage_rehearsal_and_reversal")
                from qcmc_logic import physical_count_tracked_zero_close_v2 as zero
                from qcmc_logic.api import physical_count_tracked_desk_v2 as zero_desk
                assert not zero.enabled()
                frappe.db.savepoint("pcv2_zero_test")
                try:
                    with patch.object(persistent,"enabled",return_value=True),patch.object(zero_desk,"enabled",return_value=True),patch.object(zero_desk,"posting_enabled",return_value=True):
                        try:zero.close(batch_rid,wh,digest)
                        except ValueError:pass
                        else:raise AssertionError("Shortage accepted as zero adjustment")
                        desk_review.correct(batch_rid,wh,str(uuid4()),digest,[{"batch":batch,"serial":"","location":row["location"],"expected":"2","corrected":"3"}],"Synthetic exact count")
                        rr=desk_review.review(batch_rid,wh)
                        zd=rr["plan_digest"]
                        try:zero.close(batch_rid,wh,zd)
                        except ValueError:pass
                        else:raise AssertionError("Unreviewed zero adjustment accepted")
                        desk_review.decide(batch_rid,wh,str(uuid4()),zd,"Reviewed","Synthetic verified zero count")
                        assert zero_desk.detail(batch_rid,wh)["can_close"]
                        for bad in ("0"*64,):
                            try:zero.close(batch_rid,wh,bad)
                            except ValueError:pass
                            else:raise AssertionError("Stale zero close accepted")
                        with patch.object(tracked,"_access",return_value=frappe.session.user):
                            try:zero.close(batch_rid,wh,zd)
                            except frappe.PermissionError:pass
                            else:raise AssertionError("Counter authorized own zero close")
                        counts=lambda:{dt:frappe.db.count(dt,{"item_code":items[0]}) if dt=="Stock Ledger Entry" else frappe.db.count(dt) for dt in ("Stock Entry","Stock Ledger Entry","GL Entry","Storage Allocation","Location Transfer","Pick List")}
                        before=counts()
                        try:zero.close(batch_rid,wh,zd,fail_after_release=True)
                        except RuntimeError:pass
                        else:raise AssertionError("Injected zero close failure accepted")
                        assert not zero.exists(batch_rid) and frappe.db.get_value(reserved.DOCTYPE,batch_rid,"reservation_state")=="Active"
                        try:zero_desk.close(batch_rid,wh,"zero",zd)
                        except frappe.PermissionError:pass
                        else:raise AssertionError("Unconfirmed zero close accepted")
                        closed=zero_desk.close(batch_rid,wh,"zero",zd,confirm=True)
                        assert closed["state"]=="Closed" and closed["zero_adjustment"] and not closed["native_vouchers"]
                        assert Decimal(closed["audit"]["warehouse_qty"])==3 and Decimal(closed["audit"]["stock_value"])==30
                        assert counts()==before and ownership(items[0],wh)["warehouse_qty"]==3
                        assert not frappe.db.exists(pub.PUBLICATION,batch_rid)
                        assert zero.close(batch_rid,wh,zd)["replayed"]
                        assert zero_desk.detail(batch_rid,wh)["can_cancel"]
                        frappe.db.savepoint("pcv2_zero_tamper")
                        try:
                            frappe.db.set_value(zero.CLOSE,batch_rid,"payload_sha256","0"*64)
                            try:zero.read(tracked._row(batch_rid,wh))
                            except ValueError:pass
                            else:raise AssertionError("Tampered zero close evidence accepted")
                        finally:frappe.db.rollback(save_point="pcv2_zero_tamper")
                        try:desk_review.decide(batch_rid,wh,str(uuid4()),zd,"Reviewed","Change sealed review")
                        except ValueError:pass
                        else:raise AssertionError("Zero audit review mutated")
                        with patch.object(tracked,"_access",return_value=frappe.session.user),patch.object(tracked_api,"_auth",return_value=family_fixture):
                            status=tracked_api.session_status(batch_rid,wh,"reserved-batch-device")
                            assert status["state"]=="Closed" and status["publication"]["zero_adjustment"] and status["reservation_state"]=="Released"
                        sha=closed["publication_sha256"]
                        cancelled=zero_desk.cancel(batch_rid,wh,sha,"Synthetic zero audit invalidation",confirm=True)
                        assert cancelled["state"]=="Cancelled" and counts()==before
                        assert zero.cancel(batch_rid,wh,sha,"Synthetic zero audit invalidation")["replayed"]
                        assert not zero_desk.detail(batch_rid,wh)["can_cancel"]
                        with patch.object(tracked,"_access",return_value=frappe.session.user),patch.object(tracked_api,"_auth",return_value=family_fixture):
                            assert tracked_api.session_status(batch_rid,wh,"reserved-batch-device")["state"]=="Cancelled"
                        try:zero.close(batch_rid,wh,zd)
                        except ValueError:pass
                        else:raise AssertionError("Cancelled zero close reopened")
                        checks.extend(["tracked_zero_close_review_exact_scope_and_permission","tracked_zero_close_atomic_release_no_native_or_gl_writes","tracked_zero_close_scanner_status_and_controlled_audit_cancel","tracked_zero_close_tampered_audit_rejected"])
                        exact_id=str(uuid4())
                        with patch.object(tracked,"_access",return_value=frappe.session.user),patch.object(reserved,"enabled",return_value=True):
                            exact=tracked_api.open_reserved_count(exact_id,items[0],wh,"exact-batch-device")
                            event={**be,"event_id":str(uuid4()),"baseline_sha256":exact["baseline"]["sha256"],"quantity":"3"}
                            tracked_api.sync(exact_id,wh,[event])
                            tracked_api.finalize(exact_id,wh,[event["event_id"]],0)
                        er=desk_review.review(exact_id,wh)
                        assert not er["corrections"] and all(x["original"]==x["book"] for x in er["details"])
                        desk_review.decide(exact_id,wh,str(uuid4()),er["plan_digest"],"Reviewed","Synthetic uncorrected exact count")
                        result=zero_desk.close(exact_id,wh,"zero",er["plan_digest"],confirm=True)
                        assert result["state"]=="Closed" and counts()==before and not result["native_vouchers"]
                        checks.append("tracked_zero_close_uncorrected_exact_count_and_new_session")
                finally:frappe.db.rollback(save_point="pcv2_zero_test")
                frappe.db.savepoint("pcv2_batch_relocation")
                try:
                    desk_review.correct(batch_rid,wh,str(uuid4()),digest,[{"batch":batch,"serial":"","location":locs[0],"expected":None,"corrected":"1"}],"Synthetic batch at other location")
                    rr=desk_review.review(batch_rid,wh)
                    desk_review.decide(batch_rid,wh,str(uuid4()),rr["plan_digest"],"Reviewed","Synthetic batch relocation")
                    with patch.object(persistent,"enabled",return_value=True):
                        try:zero.close(batch_rid,wh,rr["plan_digest"])
                        except ValueError:pass
                        else:raise AssertionError("Net zero redistribution accepted as no movement")
                    checks.append("tracked_zero_close_net_zero_location_variance_rejected")
                    sleep(1.1)
                    with patch.object(redistribution,"active_employee",return_value=SimpleNamespace(name=employee)):
                        result=redistribution.rehearse(batch_rid,wh,rr["plan_digest"])
                    assert result["warehouse_qty"]==3 and result["stock_value"]==30
                    assert result["native_transfers"][0]["qty"]=="1" and result["native_cancellation_verified"]
                    assert result["native_transfers"][0]["source"]==locs[1] and result["native_transfers"][0]["target"]==locs[0]
                    assert all(not frappe.db.exists("Stock Entry",v["stock_entry"]) and not frappe.db.exists("Location Transfer",v["location_transfer"]) for v in result["native_transfers"])
                    checks.append("actual_reviewed_batch_location_only_redistribution")
                    with patch.object(redistribution,"active_employee",return_value=SimpleNamespace(name=employee)),patch.object(persistent,"enabled",return_value=True):
                        sleep(1.1)
                        closed=persistent.close_redistribution_local(batch_rid,wh,rr["plan_digest"])
                        assert op.locations(op.read(items[0],wh),batch)=={locs[0]:1,locs[1]:2}
                        assert pub.read(batch_rid)["state"]=="Published"
                        assert persistent.close_redistribution_local(batch_rid,wh,rr["plan_digest"])["replayed"]
                        cancelled=persistent.cancel_local(batch_rid,wh,closed["publication_sha256"],"Synthetic batch redistribution cancellation")
                        assert cancelled["state"]=="Cancelled"
                        assert op.locations(op.read(items[0],wh),batch)=={locs[1]:3}
                        assert pub.read(batch_rid)["state"]=="Restored"
                        checks.append("persistent_batch_redistribution_close_and_restore")
                finally:frappe.db.rollback(save_point="pcv2_batch_relocation")
                # A reviewed excess still cannot enter the native shortage route.
                p=desk_review.review(batch_rid,wh)
                desk_review.correct(batch_rid,wh,str(uuid4()),p["plan_digest"],
                    [{"batch":batch,"serial":"","location":row["location"],"expected":"2","corrected":"4"}],"Synthetic excess")
                p=desk_review.review(batch_rid,wh)
                desk_review.decide(batch_rid,wh,str(uuid4()),p["plan_digest"],"Reviewed","Synthetic reviewed excess")
                try:closing.rehearse(batch_rid,wh,p["plan_digest"],expense,center)
                except ValueError as exc:assert "Only exact tracked shortage" in str(exc),str(exc)
                else:raise AssertionError("Unapproved excess entered shortage close")
                assert ownership(items[0],wh)["warehouse_qty"]==3
                checks.append("tracked_reviewed_excess_remains_blocked")
                from qcmc_logic import physical_count_tracked_excess_v2 as excess
                from qcmc_logic import physical_count_tracked_receipt_rehearsal_v2 as receiving
                aid=str(uuid4());digest=p["plan_digest"]
                try:receiving.rehearse(batch_rid,wh,aid,digest)
                except ValueError as exc:assert "approval required" in str(exc),str(exc)
                else:raise AssertionError("Unapproved excess accepted")
                args=(batch_rid,wh,aid,digest,batch,10,"Synthetic verified homogeneous cost",expense,center)
                try:excess.approve(*args[:5],20,*args[6:])
                except ValueError:pass
                else:raise AssertionError("Incorrect batch rate accepted")
                assert not desk_review.approve_excess(*args)["replayed"]
                assert desk_review.approve_excess(*args)["replayed"]
                try:excess.approve(*args[:6],"Changed reason",*args[7:])
                except ValueError:pass
                else:raise AssertionError("Conflicting approval replay accepted")
                checks.append("tracked_excess_approval_requires_exact_rate_and_uuid")
                sleep(1.1)
                from qcmc_logic import physical_count_tracked_publication_v2 as publication
                from qcmc_logic import physical_count_tracked_operational_v2 as operational
                from qcmc_logic.api.stock_reconciliation import _current_inventory_quantity,_get_physical_location_balances
                from qcmc_logic.overrides.pick_list import get_location_balances
                from qcmc_logic.warehouse_capacity import get_physical_quantities
                from qcmc_logic.api.location_transfer import _source_balance
                def assert_readers(expected):
                    state=operational.read(items[0],wh)
                    assert operational.locations(state,batch)==expected
                    assert {r.location:r.available_qty for r in get_location_balances(items[0],wh,batch)}==expected
                    assert not get_location_balances(items[0],wh,"NONEXISTENT-BATCH")
                    assert {(l):q for (i,l,u),q in get_physical_quantities(wh).items() if i==items[0]}==expected
                    assert {r.location:r.quantity for r in _get_physical_location_balances(wh) if r.item_code==items[0]}==expected
                    for l in locs:
                        assert _current_inventory_quantity(items[0],wh,l,batch)==expected.get(l,0)
                        assert _current_inventory_quantity(items[0],wh,l,"NONEXISTENT-BATCH")==0
                        assert _source_balance(frappe.get_doc("Item",items[0]),wh,frappe.get_doc("Storage Location",l),batch)==expected.get(l,0)
                def verify_publication(session_id):
                    assert_readers({locs[1]:4})
                    with patch.object(registry,"_enabled",return_value=False):
                        assert_readers({locs[1]:4})
                    checks.append("tracked_published_operational_readers_and_disabled_flags")
                def verify_restoration(session_id):
                    checkpoint=publication.read(session_id)
                    assert checkpoint["state"]=="Restored"
                    assert checkpoint["balance"]["warehouse_qty"] in (3,"3","3.0")
                    assert ownership(items[0],wh)["warehouse_qty"]==3
                    p,sha=publication._load(publication.PUBLICATION,session_id)
                    assert p["footprint"]["allocation_row"] in publication.excluded_allocations(items[0],wh)
                    for dt in (publication.PUBLICATION,publication.RESTORATION):
                        frappe.db.savepoint("pcv2_corrupt_publication")
                        frappe.db.set_value(dt,session_id,"payload_sha256","0"*64)
                        try:publication.read(session_id)
                        except ValueError as exc:assert "checksum mismatch" in str(exc),str(exc)
                        else:raise AssertionError("Corrupt tracked publication accepted")
                        frappe.db.rollback(save_point="pcv2_corrupt_publication")
                    frappe.db.savepoint("pcv2_missing_restoration")
                    frappe.db.delete(publication.RESTORATION,{"name":session_id})
                    try:ownership(items[0],wh)
                    except ValueError as exc:assert "Invalid or changed tracked allocation" in str(exc),str(exc)
                    else:raise AssertionError("Unaudited cancelled allocation ignored")
                    frappe.db.rollback(save_point="pcv2_missing_restoration")
                    assert publication.read(session_id)["state"]=="Restored"
                    checks.append("tracked_publication_and_restoration_checksum_tampering_rejected")
                    checks.append("unaudited_cancelled_allocation_fails_closed")
                    assert_readers({locs[1]:3})
                    checks.append("tracked_restored_operational_readers")
                    # Exercise an actual post-restoration native Location Transfer
                    # in an isolated savepoint after independent reservation recovery.
                    frappe.db.savepoint("pcv2_post_restore_movement")
                    try:
                        with patch.object(tracked,"_actor",return_value=reviewer):
                            release_without_posting(session_id,wh,"Synthetic subsequent movement",True)
                        sleep(1.1)
                        src=frappe.get_doc("Storage Location",locs[1]);dst=frappe.get_doc("Storage Location",locs[0])
                        sku=frappe.get_doc("Item",items[0]);request=str(uuid4())
                        entry=_stock_entry_for_transfer(sku,src,dst,Decimal(1),batch,[],"pcv2-test",request)
                        lt=_location_transfer_ledger(sku,src,dst,Decimal(1),batch,[],"pcv2-test",request,frappe.session.user,SimpleNamespace(name=employee),entry.name)
                        assert_readers({locs[0]:1,locs[1]:2})
                        assert operational.read(items[0],wh)["subsequent_evidence_rows"]==3
                        checks.append("actual_native_post_restoration_transfer_replayed_across_readers")
                    finally:frappe.db.rollback(save_point="pcv2_post_restore_movement")
                    assert_readers({locs[1]:3})
                r=receiving.rehearse(batch_rid,wh,aid,digest,after_restore=verify_restoration,after_publication=verify_publication)
                assert r["publication_verified"] and r["restoration_verified"]
                assert r["original_value"]==30 and r["adjusted_value"]==40 and r["restored_value"]==30,r
                assert not frappe.db.exists(publication.PUBLICATION,batch_rid)
                assert not frappe.db.exists(publication.RESTORATION,batch_rid)
                assert not frappe.db.exists("Stock Entry",r["voucher"]) and not frappe.db.exists("Storage Allocation",r["allocation"])
                assert ownership(items[0],wh)["warehouse_qty"]==3
                assert frappe.db.get_value(reserved.DOCTYPE,batch_rid,"reservation_state")=="Active"
                checks.append("actual_approved_batch_excess_receipt_allocation_reversal")
                for failure in ("fail_after_receipt","fail_after_allocation","fail_after_publication"):
                    sleep(1.1)
                    try:receiving.rehearse(batch_rid,wh,aid,digest,**{failure:True})
                    except RuntimeError as exc:assert "Injected tracked" in str(exc),str(exc)
                    else:raise AssertionError("Injected receipt failure accepted")
                    assert ownership(items[0],wh)["warehouse_qty"]==3
                    assert frappe.db.get_value(reserved.DOCTYPE,batch_rid,"reservation_state")=="Active"
                    assert desk_review.review(batch_rid,wh)["plan_digest"]==digest
                    assert not frappe.db.exists(publication.PUBLICATION,batch_rid)
                    assert not frappe.db.exists(publication.RESTORATION,batch_rid)
                checks.append("tracked_excess_receipt_and_allocation_failure_rollback")
                checks.append("tracked_publication_failure_rolls_back_audit_and_stock")
                frappe.db.savepoint("pcv2_persistent_excess_test")
                try:
                    with patch.object(persistent,"enabled",return_value=True):
                        sleep(1.1)
                        try:receiving._execute(batch_rid,wh,aid,digest,persistent=True,fail_after_release=True)
                        except RuntimeError as exc:assert "Injected tracked receipt release failure" in str(exc)
                        else:raise AssertionError("Injected receipt release failure accepted")
                        assert not frappe.db.exists(publication.PUBLICATION,batch_rid)
                        assert frappe.db.get_value(reserved.DOCTYPE,batch_rid,"reservation_state")=="Active"
                        assert ownership(items[0],wh)["warehouse_qty"]==3
                        checks.append("tracked_persistent_excess_release_failure_atomic_rollback")
                        sleep(1.1)
                        closed=persistent.close_excess_local(batch_rid,wh,aid,digest)
                        sha=closed["publication_sha256"]
                        assert closed["state"]=="Closed" and closed["reservation_released"]
                        assert_readers({locs[1]:4})
                        assert persistent.close_excess_local(batch_rid,wh,aid,digest)["replayed"]
                        try:persistent.close_excess_local(batch_rid,wh,str(uuid4()),digest)
                        except ValueError:pass
                        else:raise AssertionError("Conflicting excess approval retry accepted")
                        checks.append("tracked_persistent_excess_close_and_exact_retry")
                        def next_generation(actual,expect_pending=False):
                            session_id=str(uuid4())
                            counter=frappe.db.get_value(tracked.SESSION,batch_rid,"actor")
                            with patch.object(tracked,"_access",return_value=counter),patch.object(reserved,"enabled",return_value=True):
                                opened=tracked.open_capture(session_id,items[0],wh,"generation-device",reserve_inventory=True)
                                base=opened["baseline"]
                                e={"event_id":str(uuid4()),"baseline_sha256":base["sha256"],"item":items[0],"warehouse":wh,
                                    "location":locs[1],"batch":batch,"serial":"","uom":source.stock_uom,"quantity":str(actual),
                                    "expected_previous":"0","action":"ADD","reason":""}
                                tracked.sync_capture(session_id,wh,[e])
                                tracked.finalize_capture(session_id,wh,[e["event_id"]],0)
                            preview=desk_review.review(session_id,wh)
                            desk_review.decide(session_id,wh,str(uuid4()),preview["plan_digest"],"Reviewed","Synthetic later count")
                            sleep(1.1)
                            if expect_pending:
                                try:persistent.close_local(session_id,wh,preview["plan_digest"],expense,center)
                                except ValueError as exc:assert "Outstanding native valuation repost prevents tracked closing" in str(exc),str(exc)
                                else:raise AssertionError("Later closing accepted despite outstanding repost")
                                assert not frappe.db.exists(publication.PUBLICATION,session_id)
                                assert frappe.db.get_value(reserved.DOCTYPE,session_id,"reservation_state")=="Active"
                                checks.append("tracked_generation_closing_blocks_pending_native_repost")
                                # Rollback-only suite cannot execute native repost,
                                # which commits. Real completion is covered by
                                # the independent queued-worker acceptance suite.
                                with patch.object(persistent,"_pending_repost",return_value=None):
                                    result=persistent.close_local(session_id,wh,preview["plan_digest"],expense,center)
                            else:result=persistent.close_local(session_id,wh,preview["plan_digest"],expense,center)
                            assert result["state"]=="Closed"
                            return session_id,result
                        frappe.db.savepoint("pcv2_next_generation")
                        try:
                            second,closed2=next_generation(2)
                            assert_readers({locs[1]:2})
                            chain=operational.generation_chain(items[0],wh)
                            assert len(chain)==2 and chain[-1][0]["predecessor"]=={"session_id":batch_rid,"publication_sha256":sha,"restoration_sha256":None}
                            assert operational.read(items[0],wh)["generation"]==2
                            try:persistent.cancel_local(batch_rid,wh,sha,"Superseded publication")
                            except ValueError as exc:assert "Newer tracked publication" in str(exc),str(exc)
                            else:raise AssertionError("Superseded publication cancelled")
                            checks.append("tracked_second_count_supersedes_active_publication")
                            persistent.cancel_local(second,wh,closed2["publication_sha256"],"Synthetic second generation cancellation")
                            assert_readers({locs[1]:4})
                            assert operational.read(items[0],wh)["generation"]==2
                            try:persistent.cancel_local(batch_rid,wh,sha,"Superseded after later cancellation")
                            except ValueError as exc:assert "Newer tracked publication" in str(exc),str(exc)
                            else:raise AssertionError("Superseded publication cancelled after later reversal")
                            checks.append("tracked_latest_generation_cancellation_preserves_older_balance")
                        finally:frappe.db.rollback(save_point="pcv2_next_generation")
                        assert_readers({locs[1]:4})
                        try:persistent.cancel_local(batch_rid,wh,sha,"Synthetic excess failure",fail_after_reverse=True)
                        except RuntimeError as exc:assert "Injected persistent tracked reversal failure" in str(exc)
                        else:raise AssertionError("Injected excess reversal failure accepted")
                        assert_readers({locs[1]:4})
                        assert not frappe.db.exists(publication.RESTORATION,batch_rid)
                        checks.append("tracked_persistent_excess_cancel_failure_preserves_closed_state")
                        cancelled=persistent.cancel_local(batch_rid,wh,sha,"Synthetic excess cancellation")
                        assert cancelled["state"]=="Cancelled"
                        assert_readers({locs[1]:3})
                        assert persistent.cancel_local(batch_rid,wh,sha,"Synthetic excess cancellation")["replayed"]
                        checks.append("tracked_persistent_excess_cancel_and_exact_retry")
                        second,closed2=next_generation(2,expect_pending=True)
                        assert_readers({locs[1]:2})
                        chain=operational.generation_chain(items[0],wh)
                        assert len(chain)==2 and chain[-1][0]["predecessor"]["restoration_sha256"]==chain[0][3]
                        assert chain[0][3]
                        try:persistent.cancel_local(second,wh,closed2["publication_sha256"],"Synthetic later count restoration")
                        except ValueError as exc:assert "Outstanding native valuation repost" in str(exc),str(exc)
                        else:raise AssertionError("Later generation cancelled with outstanding repost")
                        assert_readers({locs[1]:2})
                        checks.append("tracked_generation_cancellation_blocks_pending_native_repost")
                        # This rollback-only test cannot run a native repost (it
                        # commits internally). Simulate only its cleared status;
                        # actual queued completion is covered by isolated RQ tests.
                        with patch.object(persistent,"_pending_repost",return_value=None):
                            persistent.cancel_local(second,wh,closed2["publication_sha256"],"Synthetic later count restoration")
                        assert_readers({locs[1]:3})
                        checks.append("tracked_generation_after_restoration_and_cancellation")
                finally:frappe.db.rollback(save_point="pcv2_persistent_excess_test")
                assert not frappe.db.exists(publication.PUBLICATION,batch_rid)
                assert frappe.db.get_value(reserved.DOCTYPE,batch_rid,"reservation_state")=="Active"
                desk_review.decide(batch_rid,wh,str(uuid4()),digest,"Reviewed","Superseding synthetic decision")
                try:receiving.rehearse(batch_rid,wh,aid,digest)
                except ValueError as exc:assert "approval stale" in str(exc),str(exc)
                else:raise AssertionError("Old decision approval accepted")
                checks.append("tracked_excess_approval_stale_after_new_decision")
            with patch.object(tracked,"_actor",return_value=reviewer):
                release_without_posting(batch_rid,wh,"Synthetic batch test completed",True)
            from qcmc_logic import physical_count_identity_investigation_v2 as investigation
            frappe.db.savepoint("pcv2_unknown_identity")
            try:
                unknown_sid=str(uuid4())
                with patch.object(reserved,"enabled",return_value=True):
                    opened=tracked_api.open_reserved_count(unknown_sid,items[1],wh,"investigation-device")
                unknown_base=opened["baseline"]
                new_serial=items[1]+"-UNKNOWN"
                old_serial=items[1]+"-3"
                obs_id=str(uuid4());old_id=str(uuid4())
                args=(unknown_sid,wh,obs_id,"",new_serial,locs[0],"1","Synthetic unread identity")
                assert not tracked_api.report_unknown_identity(*args)["replayed"]
                assert tracked_api.report_unknown_identity(*args)["replayed"]
                for bad in [(unknown_sid,wh,obs_id,"",new_serial,locs[1],"1","Changed observation"),
                    (unknown_sid,wh,str(uuid4()),"",new_serial.lower(),locs[1],"1","Duplicate observation"),
                    (unknown_sid,wh,str(uuid4()),"",serials[0],locs[1],"1","Known serial"),
                    (unknown_sid,wh,str(uuid4()),"",items[1]+"-INVALID",locs[1],"2","Invalid serial quantity")]:
                    try:tracked_api.report_unknown_identity(*bad)
                    except ValueError:pass
                    else:raise AssertionError("Invalid unknown identity observation accepted")
                tracked_api.report_unknown_identity(unknown_sid,wh,old_id,"",old_serial,locs[0],"1","Previously issued serial")
                checks.append("unknown_serial_quarantine_exact_retry_and_duplicate_guards")
                from qcmc_logic import physical_count_tracked_recovery_v2 as recovery
                assert recovery.ready()
                saved_intent={"record_id":obs_id,"batch":"","serial":new_serial,"location":locs[0],"qty":"1","reason":"Synthetic unread identity"}
                assert tracked_api.recover_unknown_intent(unknown_sid,wh,"investigation-device",[],saved_intent,True)["outcome"]=="Recorded"
                withdrawn={**saved_intent,"record_id":str(uuid4()),"serial":items[1]+"-WITHDRAWN"}
                try:tracked_api.recover_unknown_intent(unknown_sid,wh,"wrong-device",[],withdrawn,True)
                except frappe.PermissionError:pass
                else:raise AssertionError("Wrong device recovered observation")
                try:tracked_api.recover_unknown_intent(unknown_sid,wh,"investigation-device",[],withdrawn)
                except ValueError:pass
                else:raise AssertionError("Unconfirmed withdrawal accepted")
                result=tracked_api.recover_unknown_intent(unknown_sid,wh,"investigation-device",[],withdrawn,True)
                assert result["outcome"]=="Withdrawn" and recovery.fenced(withdrawn["record_id"])
                assert tracked_api.recover_unknown_intent(unknown_sid,wh,"investigation-device",[],withdrawn,True)==result
                try:tracked_api.report_unknown_identity(unknown_sid,wh,withdrawn["record_id"],"",withdrawn["serial"],locs[0],"1",withdrawn["reason"])
                except ValueError as exc:assert "withdrawn" in str(exc)
                else:raise AssertionError("Late withdrawn report accepted")
                assert not frappe.db.exists(investigation.OBSERVATION,withdrawn["record_id"])
                checks.append("tracked_observation_recovery_recorded_and_withdrawn_fenced")
                unknown_events=[{**first,"event_id":str(uuid4()),"baseline_sha256":unknown_base["sha256"]},
                    {**missing,"event_id":str(uuid4()),"baseline_sha256":unknown_base["sha256"]}]
                try:tracked_api.sync(unknown_sid,wh,[{**unknown_events[0],"serial":new_serial}])
                except ValueError:pass
                else:raise AssertionError("Unknown identity entered count journal")
                tracked_api.sync(unknown_sid,wh,unknown_events)
                ids=[e["event_id"] for e in unknown_events]
                try:tracked_api.finalize(unknown_sid,wh,ids,0)
                except ValueError as exc:assert "quarantine" in str(exc),str(exc)
                else:raise AssertionError("Pending observation finalized")
                try:desk_review.investigate_unknown_identities(unknown_sid,wh)
                except frappe.PermissionError:pass
                else:raise AssertionError("Counter investigated own observation")
                with patch.object(tracked,"_access",return_value=reviewer):
                    data=desk_review.investigate_unknown_identities(unknown_sid,wh)
                    by_id={v["observation"]["record_id"]:v for v in data["observations"]}
                    new_ev=by_id[obs_id]["evidence"];old_ev=by_id[old_id]["evidence"]
                    assert new_ev["status"]=="Unregistered identity",new_ev
                    assert old_ev["status"]=="Registered without positive native balance",old_ev
                    assert old_ev["total_qty"]=="0" and old_ev["positive_warehouses"]==0
                    wrong=investigation.evidence({"item":items[0],"warehouse":wh,"batch":"","serial":serials[0]})
                    assert wrong["status"]=="Identity conflict"
                    positive=investigation.evidence({"item":items[1],"warehouse":wh,"batch":"","serial":serials[0]})
                    assert positive["status"]=="Existing native stock" and positive["total_qty"]=="1"
                    checks.append("unknown_identity_native_master_and_ownership_evidence")
                    try:desk_review.decide_unknown_identity(unknown_sid,wh,str(uuid4()),obs_id,"0"*64,"Potential excess","Synthetic",20,"Source reference")
                    except ValueError as exc:assert "evidence changed" in str(exc),str(exc)
                    else:raise AssertionError("Stale unknown identity evidence accepted")
                    approval_id=str(uuid4())
                    decision_args=(unknown_sid,wh,approval_id,obs_id,new_ev["evidence_sha256"],"Potential excess","Synthetic proposed excess",20,"Unverified source reference")
                    assert not desk_review.decide_unknown_identity(*decision_args)["replayed"]
                    assert desk_review.decide_unknown_identity(*decision_args)["replayed"]
                    try:desk_review.decide_unknown_identity(*decision_args[:-1],"Different reference")
                    except ValueError:pass
                    else:raise AssertionError("Conflicting investigation decision accepted")
                try:tracked_api.finalize(unknown_sid,wh,ids,0)
                except ValueError as exc:assert "quarantine" in str(exc)
                else:raise AssertionError("Unapproved potential excess finalized")
                assert frappe.db.get_value(reserved.DOCTYPE,unknown_sid,"reservation_state")=="Active"
                assert not frappe.db.exists("Serial No",new_serial)
                assert ownership(items[1],wh)["warehouse_qty"]==2
                checks.append("potential_excess_approval_is_diagnostic_and_blocks_finalization")
                from qcmc_logic import physical_count_unknown_receipt_rehearsal_v2 as unknown_receipt
                frappe.db.savepoint("pcv2_new_serial_rehearsal")
                try:
                    tracked_api.sync(unknown_sid,wh,[{**unknown_events[1],"event_id":str(uuid4()),"quantity":"1","reason":"Synthetic serial recounted"}])
                    reference=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":receipts[1],"is_cancelled":0},"name")
                    with patch.object(tracked,"_access",return_value=reviewer):
                        desk_review.decide_unknown_identity(unknown_sid,wh,str(uuid4()),old_id,old_ev["evidence_sha256"],"Erroneous observation","Synthetic old label")
                        cost_id=str(uuid4())
                        desk_review.decide_unknown_identity(unknown_sid,wh,cost_id,obs_id,new_ev["evidence_sha256"],"Potential excess","Comparable native cost",10,reference)
                        sleep(1.1)
                        result=unknown_receipt.rehearse(unknown_sid,wh,obs_id,cost_id,expense,center)
                        assert (result["original_qty"],result["adjusted_qty"],result["restored_qty"])==(2,3,2),result
                        assert (result["original_value"],result["adjusted_value"],result["restored_value"])==(20,30,20),result
                        assert not frappe.db.exists("Serial No",new_serial) and not frappe.db.exists("Stock Entry",result["voucher"]) and not frappe.db.exists("Storage Allocation",result["allocation"])
                        checks.append("actual_new_serial_receipt_allocation_reversal")
                        from qcmc_logic import physical_count_identity_acquisition_v2 as acquisition
                        acquire_id=str(uuid4())
                        acq_args=(unknown_sid,wh,acquire_id,obs_id,cost_id,expense,center,"Synthetic acquisition document A","Independent fixture attestation of acquisition and reason for absence")
                        try:acquisition.approve(*acq_args)
                        except frappe.PermissionError:pass
                        else:raise AssertionError("Investigator approved own acquisition")
                        approver=frappe.db.get_value("User",{"enabled":1,"name":["not in",[frappe.session.user,"Guest",reviewer]]},"name")
                        assert approver
                        with patch.object(tracked,"_access",return_value=approver):
                            try:acquisition.approve(*acq_args[:-2],reference,acq_args[-1])
                            except ValueError as exc:assert "Separate acquisition" in str(exc)
                            else:raise AssertionError("Comparable cost accepted as acquisition evidence")
                            approved=acquisition.approve(*acq_args)
                            assert not approved["replayed"] and not approved["posting_authorized"]
                            assert acquisition.approve(*acq_args)["replayed"]
                            try:acquisition.approve(*acq_args[:-1],"Changed attestation")
                            except ValueError:pass
                            else:raise AssertionError("Conflicting acquisition retry accepted")
                            sleep(1.1)
                            r=acquisition.rehearse_approved(unknown_sid,wh,acquire_id)
                            assert r["acquisition_audit_verified"] and r["restored_value"]==20
                            assert not frappe.db.exists(pub.PUBLICATION,unknown_sid) and not frappe.db.exists(pub.RESTORATION,unknown_sid)
                            assert not frappe.db.exists("Serial No",new_serial)
                            checks.append("independent_acquisition_approval_serial_publication_and_restoration")
                            frappe.db.savepoint("pcv2_acquisition_tamper")
                            try:
                                frappe.db.set_value(acquisition.DOCTYPE,acquire_id,"payload_sha256","0"*64)
                                try:acquisition.approved(unknown_sid,wh,acquire_id)
                                except ValueError:pass
                                else:raise AssertionError("Tampered acquisition approved")
                            finally:frappe.db.rollback(save_point="pcv2_acquisition_tamper")
                            checks.append("acquisition_approval_checksum_guard")
                            frappe.db.savepoint("pcv2_acquisition_stale_events")
                            try:
                                with patch.object(tracked,"_access",return_value=frappe.session.user):
                                    tracked_api.sync(unknown_sid,wh,[{**unknown_events[0],"event_id":str(uuid4()),"action":"RECOUNT","expected_previous":"1","quantity":"1","reason":"Synthetic count evidence changed"}])
                                try:acquisition.approved(unknown_sid,wh,acquire_id)
                                except ValueError as exc:assert "stale" in str(exc),str(exc)
                                else:raise AssertionError("Changed count journal approval accepted")
                            finally:frappe.db.rollback(save_point="pcv2_acquisition_stale_events")
                            checks.append("acquisition_approval_stale_after_count_event")
                            from qcmc_logic import physical_count_unknown_persistent_v2 as up
                            assert not up.enabled()
                            try:up.close_local(unknown_sid,wh,acquire_id,approved["approval_sha256"])
                            except frappe.PermissionError:pass
                            else:raise AssertionError("Unknown persistent close enabled by default")
                            frappe.db.savepoint("pcv2_unknown_persistent")
                            try:
                                with patch.object(up,"enabled",return_value=True),patch.object(persistent,"enabled",return_value=True):
                                    try:up.close_local(unknown_sid,wh,acquire_id,approved["approval_sha256"])
                                    except ValueError as exc:assert "acknowledgement" in str(exc)
                                    else:raise AssertionError("Close accepted without counter acknowledgement")
                                    event_ids=[e["event_id"] for e in tracked._events(tracked._row(unknown_sid,wh))]
                                    with patch.object(tracked,"_access",return_value=frappe.session.user):
                                        try:up.acknowledge(unknown_sid,wh,acquire_id,event_ids,1)
                                        except ValueError:pass
                                        else:raise AssertionError("Pending offline events accepted")
                                        with patch.object(tracked_api,"_auth",return_value=family_fixture):
                                            preview=tracked_api.acquisition_preview(unknown_sid,wh)
                                            assert preview["approval"]["record_id"]==acquire_id and preview["acquisition_sha256"]==approved["approval_sha256"] and not preview["acknowledged"]
                                            assert set(preview["event_ids"])==set(event_ids) and preview["posting_authorized"] is False
                                            for sha,manifest,pending in (("0"*64,event_ids,0),(approved["approval_sha256"],[],0),(approved["approval_sha256"],event_ids,1)):
                                                try:tracked_api.acknowledge_acquisition(unknown_sid,wh,acquire_id,sha,manifest,pending)
                                                except ValueError:pass
                                                else:raise AssertionError("Invalid scanner acknowledgement accepted")
                                            assert not tracked_api.acknowledge_acquisition(unknown_sid,wh,acquire_id,approved["approval_sha256"],event_ids,0)["replayed"]
                                            assert tracked_api.acknowledge_acquisition(unknown_sid,wh,acquire_id,approved["approval_sha256"],event_ids,0)["replayed"]
                                            assert tracked_api.acquisition_preview(unknown_sid,wh)["acknowledged"]
                                            rec=tracked_api.recover_acquisition_intent(unknown_sid,wh,"investigation-device",event_ids,acquire_id,approved["approval_sha256"],True)
                                            assert rec["outcome"]=="Acknowledged"
                                            try:tracked_api.recover_acquisition_intent(unknown_sid,wh,"investigation-device",event_ids,acquire_id,"0"*64,True)
                                            except ValueError:pass
                                            else:raise AssertionError("Wrong recovery digest accepted")
                                    frappe.db.savepoint("pcv2_approval_recovery")
                                    try:
                                        replacement_id=str(uuid4())
                                        replacement=acquisition.approve(unknown_sid,wh,replacement_id,*acq_args[3:])
                                        with patch.object(tracked,"_access",return_value=frappe.session.user),patch.object(tracked_api,"_auth",return_value=family_fixture):
                                            rec=tracked_api.recover_acquisition_intent(unknown_sid,wh,"investigation-device",event_ids,acquire_id,approved["approval_sha256"],True)
                                            assert rec["outcome"]=="Superseded"
                                            current=tracked_api.recover_acquisition_intent(unknown_sid,wh,"investigation-device",event_ids,replacement_id,replacement["approval_sha256"],True)
                                            assert current["outcome"]=="Retry required"
                                            try:tracked_api.acknowledge_acquisition(unknown_sid,wh,acquire_id,approved["approval_sha256"],event_ids,0)
                                            except ValueError:pass
                                            else:raise AssertionError("Superseded acquisition acknowledged")
                                            assert not tracked_api.acknowledge_acquisition(unknown_sid,wh,replacement_id,replacement["approval_sha256"],event_ids,0)["replayed"]
                                            tracked_api.sync(unknown_sid,wh,[{**unknown_events[0],"event_id":str(uuid4()),"action":"RECOUNT","expected_previous":"1","quantity":"1","reason":"Synthetic stale approval recovery"}])
                                            updated=[e["event_id"] for e in tracked._events(tracked._row(unknown_sid,wh))]
                                            rec=tracked_api.recover_acquisition_intent(unknown_sid,wh,"investigation-device",updated,replacement_id,replacement["approval_sha256"],True)
                                            assert rec["outcome"]=="Stale"
                                    finally:frappe.db.rollback(save_point="pcv2_approval_recovery")
                                    checks.append("tracked_acquisition_recovery_acknowledged_superseded_stale_and_retry")
                                    checks.append("unknown_persistent_requires_counter_acknowledgement")
                                    checks.append("tracked_scanner_acquisition_preview_exact_ack_and_retry")
                                    from qcmc_logic.api import physical_count_tracked_desk_v2 as desk
                                    assert not desk.enabled() and not desk.posting_enabled()
                                    try:desk.close(unknown_sid,wh,"unknown",approved["approval_sha256"],acquire_id,confirm=True)
                                    except frappe.PermissionError:pass
                                    else:raise AssertionError("Disabled Desk posting accepted")
                                    with patch.object(desk,"enabled",return_value=True),patch.object(desk,"posting_enabled",return_value=True):
                                        dashboard=desk.detail(unknown_sid,wh)
                                        assert dashboard["route"]=="unknown" and dashboard["can_close"] and dashboard["acquisition_sha256"]==approved["approval_sha256"],dashboard
                                        assert any(x["name"]==unknown_sid for x in desk.sessions(items[1],wh))
                                        with patch.object(tracked,"_access",return_value=frappe.session.user):
                                            try:desk.detail(unknown_sid,wh)
                                            except frappe.PermissionError:pass
                                            else:raise AssertionError("Counter accessed independent dashboard")
                                        try:desk.close(unknown_sid,wh,"unknown",approved["approval_sha256"],acquire_id)
                                        except frappe.PermissionError:pass
                                        else:raise AssertionError("Unconfirmed Desk close accepted")
                                        with patch.object(desk,"_permission",return_value=False):
                                            assert not desk.detail(unknown_sid,wh)["can_close"]
                                            try:desk.close(unknown_sid,wh,"unknown",approved["approval_sha256"],acquire_id,confirm=True)
                                            except frappe.PermissionError:pass
                                            else:raise AssertionError("Missing native permissions accepted")
                                    checks.append("tracked_desk_unknown_preview_and_permission_gates")
                                    p=acquisition.approved(unknown_sid,wh,acquire_id)
                                    for failure in ("publication","release"):
                                        sleep(1.1)
                                        try:unknown_receipt.rehearse(unknown_sid,wh,obs_id,cost_id,expense,center,acquisition_approval=p,persistent_close=True,fail_after=failure)
                                        except RuntimeError as exc:assert "Injected unknown" in str(exc),str(exc)
                                        else:raise AssertionError("Unknown persistent failure accepted")
                                        assert not frappe.db.exists(pub.PUBLICATION,unknown_sid) and not frappe.db.exists("Serial No",new_serial)
                                        assert frappe.db.get_value(reserved.DOCTYPE,unknown_sid,"reservation_state")=="Active"
                                        assert frappe.db.get_value(tracked.SESSION,unknown_sid,"capture_state")=="Open"
                                    checks.append("unknown_persistent_publication_and_release_rollback")
                                    sleep(1.1)
                                    with patch.object(desk,"enabled",return_value=True),patch.object(desk,"posting_enabled",return_value=True):
                                        closed=desk.close(unknown_sid,wh,"unknown",approved["approval_sha256"],acquire_id,confirm=True)
                                        dashboard=desk.detail(unknown_sid,wh)
                                        assert dashboard["publication"]["state"]=="Closed" and dashboard["can_cancel"] and not dashboard["can_close"]
                                    assert closed["state"]=="Closed" and closed["reservation_released"]
                                    with patch.object(tracked,"_access",return_value=frappe.session.user),patch.object(tracked_api,"_auth",return_value=family_fixture):
                                        device=tracked._row(unknown_sid,wh).device_id
                                        status=tracked_api.session_status(unknown_sid,wh,device)
                                        assert status["state"]=="Closed" and status["reservation_state"]=="Released" and status["publication"]["publication_sha256"]==closed["publication_sha256"]
                                        assert set(status["event_ids"])==set(event_ids) and status["posting_authorized"] is False
                                        try:tracked_api.session_status(unknown_sid,wh,"wrong-device")
                                        except frappe.PermissionError:pass
                                        else:raise AssertionError("Foreign device accessed tracked status")
                                    assert frappe.db.get_value(tracked.SESSION,unknown_sid,"capture_state")=="Finalized"
                                    assert op.locations(op.read(items[1],wh),serial=new_serial)=={locs[0]:1}
                                    assert Decimal(str(pub.read(unknown_sid)["balance"]["stock_value"]))==30
                                    assert up.close_local(unknown_sid,wh,acquire_id,approved["approval_sha256"])["replayed"]
                                    try:persistent.cancel_local(unknown_sid,wh,closed["publication_sha256"],"Synthetic failure",fail_after_reverse=True)
                                    except RuntimeError as exc:assert "Injected persistent" in str(exc)
                                    else:raise AssertionError("Unknown cancellation failure accepted")
                                    assert op.locations(op.read(items[1],wh),serial=new_serial)=={locs[0]:1}
                                    with patch.object(desk,"enabled",return_value=True),patch.object(desk,"posting_enabled",return_value=True):
                                        cancelled=desk.cancel(unknown_sid,wh,closed["publication_sha256"],"Synthetic acquisition cancellation",confirm=True)
                                        dashboard=desk.detail(unknown_sid,wh)
                                        assert dashboard["publication"]["state"]=="Cancelled" and not dashboard["can_cancel"]
                                    checks.append("tracked_desk_unknown_close_cancel_and_historical_dashboard")
                                    with patch.object(tracked,"_access",return_value=frappe.session.user),patch.object(tracked_api,"_auth",return_value=family_fixture):
                                        status=tracked_api.session_status(unknown_sid,wh,device)
                                        assert status["state"]=="Cancelled" and status["publication"]["publication_sha256"]==closed["publication_sha256"]
                                    checks.append("tracked_scanner_authoritative_closed_cancelled_and_device_guard")
                                    assert cancelled["state"]=="Cancelled"
                                    assert op.locations(op.read(items[1],wh),serial=new_serial)=={}
                                    assert Decimal(str(pub.read(unknown_sid)["balance"]["stock_value"]))==20
                                    assert frappe.db.exists("Serial No",new_serial)
                                    assert persistent.cancel_local(unknown_sid,wh,closed["publication_sha256"],"Synthetic acquisition cancellation")["replayed"]
                                    checks.append("persistent_unknown_serial_close_cancel_and_exact_retries")
                            finally:frappe.db.rollback(save_point="pcv2_unknown_persistent")
                            assert not frappe.db.exists("Serial No",new_serial)
                        for failure in ("receipt","allocation","reversal"):
                            sleep(1.1)
                            try:unknown_receipt.rehearse(unknown_sid,wh,obs_id,cost_id,expense,center,fail_after=failure)
                            except RuntimeError as exc:assert "Injected " in str(exc),str(exc)
                            else:raise AssertionError("Unknown identity failure accepted")
                            assert not frappe.db.exists("Serial No",new_serial) and ownership(items[1],wh)["warehouse_qty"]==2
                            assert frappe.db.get_value(reserved.DOCTYPE,unknown_sid,"reservation_state")=="Active"
                        checks.append("new_serial_failure_rolls_back_master_and_stock")
                        bad_cost=str(uuid4())
                        desk_review.decide_unknown_identity(unknown_sid,wh,bad_cost,obs_id,new_ev["evidence_sha256"],"Potential excess","Incorrect comparable rate",20,reference)
                        try:unknown_receipt.rehearse(unknown_sid,wh,obs_id,bad_cost,expense,center)
                        except ValueError as exc:assert "rate differs" in str(exc),str(exc)
                        else:raise AssertionError("Unverified comparable rate accepted")
                        checks.append("new_identity_comparable_rate_required")
                        for identity in (serials[0],old_serial):
                            try:unknown_receipt._absent({"item":items[1],"batch":"","serial":identity})
                            except ValueError as exc:assert "unregistered" in str(exc)
                            else:raise AssertionError("Registered serial accepted as new")
                        checks.append("new_identity_rejects_registered_active_and_issued_serials")
                        other_wh=frappe.db.get_value("Warehouse",{"company":ref.company,"is_group":0,"disabled":0,"name":["!=",wh],"custom_wh_code":["is","set"]},"name")
                        assert other_wh
                        frappe.db.savepoint("pcv2_duplicate_native_receipt")
                        try:
                            d=frappe.new_doc("Stock Entry")
                            d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
                            d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
                            if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
                            if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
                            d.append("items",{"item_code":items[1],"qty":1,"uom":source.stock_uom,"stock_uom":source.stock_uom,"conversion_factor":1,
                                "t_warehouse":other_wh,"basic_rate":10,"set_basic_rate_manually":1,"expense_account":expense,"cost_center":center,
                                "use_serial_batch_fields":1,"serial_no":serials[0]})
                            try:d.insert();d.submit()
                            except frappe.ValidationError as exc:
                                assert "serial" in str(exc).lower(),str(exc)
                            else:raise AssertionError("Native second warehouse duplicate receipt accepted")
                        finally:frappe.db.rollback(save_point="pcv2_duplicate_native_receipt")
                        assert ownership(items[1],wh)["warehouse_qty"]==2
                        assert not frappe.db.exists("Stock Ledger Entry",{"item_code":items[1],"warehouse":other_wh,"is_cancelled":0})
                        checks.append("native_duplicate_serial_receipt_other_warehouse_rejected")
                finally:frappe.db.rollback(save_point="pcv2_new_serial_rehearsal")
                with patch.object(tracked,"_access",return_value=reviewer):
                    for oid,ev in ((obs_id,new_ev),(old_id,old_ev)):
                        desk_review.decide_unknown_identity(unknown_sid,wh,str(uuid4()),oid,ev["evidence_sha256"],"Erroneous observation","Synthetic verified label not physical inventory")
                assert tracked_api.finalize(unknown_sid,wh,ids,0)["state"]=="Finalized"
                assert tracked_api.finalize(unknown_sid,wh,ids,0)["replayed"]
                with patch.object(tracked,"_access",return_value=reviewer):
                    reviewed=desk_review.review(unknown_sid,wh)
                    assert reviewed["baseline_current"] and len(reviewed["details"])==2
                    frappe.db.savepoint("pcv2_unknown_tamper")
                    try:
                        frappe.db.set_value(investigation.OBSERVATION,obs_id,"payload_sha256","0"*64)
                        try:desk_review.review(unknown_sid,wh)
                        except ValueError:pass
                        else:raise AssertionError("Altered observation accepted")
                    finally:frappe.db.rollback(save_point="pcv2_unknown_tamper")
                    assert desk_review.review(unknown_sid,wh)["plan_digest"]==reviewed["plan_digest"]
                checks.append("resolved_unknown_identity_sealed_manifest_and_tamper_guard")
                with patch.object(tracked,"_actor",return_value=reviewer):
                    release_without_posting(unknown_sid,wh,"Synthetic identity investigation completed",True)
                unknown_batch_sid=str(uuid4());unknown_batch=items[0]+"-UNKNOWN"
                with patch.object(reserved,"enabled",return_value=True):
                    opened=tracked_api.open_reserved_count(unknown_batch_sid,items[0],wh,"batch-investigation-device")
                bid=str(uuid4())
                tracked_api.report_unknown_identity(unknown_batch_sid,wh,bid,unknown_batch,"",locs[0],"2","Synthetic unidentified batch")
                with patch.object(tracked,"_access",return_value=reviewer):
                    data=desk_review.investigate_unknown_identities(unknown_batch_sid,wh)
                    assert data["observations"][0]["evidence"]["status"]=="Unregistered identity"
                    assert not data["posting_authorized"]
                assert not frappe.db.exists("Batch",unknown_batch)
                assert ownership(items[0],wh)["warehouse_qty"]==3
                checks.append("unknown_batch_quarantine_no_native_creation")
                base2=opened["baseline"]
                tracked_api.sync(unknown_batch_sid,wh,[{"event_id":str(uuid4()),"baseline_sha256":base2["sha256"],"item":items[0],"warehouse":wh,
                    "location":locs[1],"batch":batch,"serial":"","uom":source.stock_uom,"quantity":"3","expected_previous":"0","action":"ADD","reason":""}])
                with patch.object(tracked,"_access",return_value=reviewer):
                    reference=frappe.db.get_value("Stock Ledger Entry",{"voucher_type":"Stock Entry","voucher_no":receipts[0],"is_cancelled":0},"name")
                    bid_dec=str(uuid4())
                    desk_review.decide_unknown_identity(unknown_batch_sid,wh,bid_dec,bid,data["observations"][0]["evidence"]["evidence_sha256"],"Potential excess","Comparable native cost",10,reference)
                    sleep(1.1)
                    result=unknown_receipt.rehearse(unknown_batch_sid,wh,bid,bid_dec,expense,center)
                    assert (result["original_qty"],result["adjusted_qty"],result["restored_qty"])==(3,5,3),result
                    assert (result["original_value"],result["adjusted_value"],result["restored_value"])==(30,50,30),result
                    assert not frappe.db.exists("Batch",unknown_batch) and not frappe.db.exists("Stock Entry",result["voucher"])
                    checks.append("actual_new_batch_receipt_allocation_reversal")
                    with patch.object(tracked,"_access",return_value=approver):
                        batch_acq_id=str(uuid4())
                        acquisition.approve(unknown_batch_sid,wh,batch_acq_id,bid,bid_dec,expense,center,"Synthetic acquisition document B","Independent fixture batch acquisition attestation")
                        sleep(1.1)
                        r=acquisition.rehearse_approved(unknown_batch_sid,wh,batch_acq_id)
                        assert r["acquisition_audit_verified"] and r["restored_value"]==30
                        assert not frappe.db.exists(pub.PUBLICATION,unknown_batch_sid) and not frappe.db.exists(pub.RESTORATION,unknown_batch_sid)
                        assert not frappe.db.exists("Batch",unknown_batch)
                        checks.append("independent_acquisition_approval_batch_publication_and_restoration")
                        frappe.db.savepoint("pcv2_unknown_batch_persistent")
                        try:
                            with patch.object(up,"enabled",return_value=True),patch.object(persistent,"enabled",return_value=True):
                                p=acquisition.approved(unknown_batch_sid,wh,batch_acq_id)
                                with patch.object(tracked,"_access",return_value=frappe.session.user):
                                    ack=up.acknowledge(unknown_batch_sid,wh,batch_acq_id,[e["event_id"] for e in tracked._events(tracked._row(unknown_batch_sid,wh))],0)
                                sleep(1.1)
                                closed=up.close_local(unknown_batch_sid,wh,batch_acq_id,ack["acquisition_sha256"])
                                def verify_new_batch_readers(active):
                                    expected={locs[1]:3,**({locs[0]:2} if active else {})}
                                    new_expected={locs[0]:2} if active else {}
                                    assert op.locations(op.read(items[0],wh))==expected
                                    assert op.locations(op.read(items[0],wh),unknown_batch)==new_expected
                                    assert {r.location:r.available_qty for r in pick_qty(items[0],wh,unknown_batch)}==new_expected
                                    assert {l:q for (i,l,u),q in capacity_qty(wh).items() if i==items[0]}==expected
                                    assert {r.location:r.quantity for r in report_qty(wh) if r.item_code==items[0]}==expected
                                    for l in locs:
                                        assert scan_qty(items[0],wh,l,unknown_batch)==new_expected.get(l,0)
                                        assert transfer_qty(frappe.get_doc("Item",items[0]),wh,frappe.get_doc("Storage Location",l),unknown_batch)==new_expected.get(l,0)
                                verify_new_batch_readers(True)
                                with patch.object(registry,"_enabled",return_value=False):
                                    verify_new_batch_readers(True)
                                    for v in closed["native_vouchers"]:
                                        for dt,k in (("Stock Entry","voucher"),("Storage Allocation","allocation")):
                                            try:pub.guard_native_cancel(frappe.get_doc(dt,v[k]),"before_cancel")
                                            except frappe.ValidationError:pass
                                            else:raise AssertionError("Unprotected acquisition voucher")
                                frappe.db.savepoint("pcv2_unknown_seal_tamper")
                                try:
                                    frappe.db.set_value(acquisition.DOCTYPE,batch_acq_id,"payload_sha256","0"*64)
                                    try:op.read(items[0],wh)
                                    except ValueError:pass
                                    else:raise AssertionError("Operational reader accepted altered acquisition")
                                finally:frappe.db.rollback(save_point="pcv2_unknown_seal_tamper")
                                checks.append("persistent_unknown_acquisition_seal_and_disabled_guards")
                                assert persistent.cancel_local(unknown_batch_sid,wh,closed["publication_sha256"],"Synthetic batch acquisition cancellation")["state"]=="Cancelled"
                                verify_new_batch_readers(False)
                                assert frappe.db.exists("Batch",unknown_batch)
                                assert Decimal(str(pub.read(unknown_batch_sid)["balance"]["stock_value"]))==30
                                checks.append("persistent_unknown_batch_close_cancel_all_readers")
                        finally:frappe.db.rollback(save_point="pcv2_unknown_batch_persistent")
                        assert not frappe.db.exists("Batch",unknown_batch)
                    try:unknown_receipt.rehearse(unknown_batch_sid,wh,bid,bid_dec,expense,center,fail_after="master")
                    except RuntimeError as exc:assert "Injected unknown master" in str(exc)
                    else:raise AssertionError("Batch master failure accepted")
                    assert not frappe.db.exists("Batch",unknown_batch)
                    checks.append("new_batch_master_failure_rollback")
            finally:frappe.db.rollback(save_point="pcv2_unknown_identity")
            assert not frappe.db.exists(investigation.OBSERVATION,{"capture_session":unknown_sid})
            assert not frappe.db.exists(investigation.DECISION,{"capture_session":unknown_sid})
            assert not frappe.db.exists(tracked.SESSION,unknown_sid)
            assert not frappe.db.exists(tracked.SESSION,unknown_batch_sid)
            # Real second homogeneous batch with a distinct cost; one plan
            # moves B1, issues B1 and receives B2 without netting identities.
            from qcmc_logic import physical_count_tracked_mixed_v2 as mixed
            frappe.db.savepoint("pcv2_mixed_fixture")
            try:
                second_batch=items[0]+"-B2"
                frappe.get_doc({"doctype":"Batch","batch_id":second_batch,"item":items[0]}).insert(ignore_permissions=True)
                sleep(1.1)
                d=frappe.new_doc("Stock Entry")
                d.company,d.purpose,d.stock_entry_type=ref.company,"Material Receipt","Material Receipt"
                d.posting_date,d.posting_time=nowdate(),nowtime();d.apply_putaway_rule=0
                if d.meta.has_field("custom_storage_allocation_enabled"):d.custom_storage_allocation_enabled=0
                if d.meta.has_field("custom_wh_code"):d.custom_wh_code="PCOUNT"
                d.append("items",{"item_code":items[0],"qty":2,"uom":source.stock_uom,"stock_uom":source.stock_uom,
                    "conversion_factor":1,"t_warehouse":wh,"basic_rate":20,"set_basic_rate_manually":1,"expense_account":expense,
                    "cost_center":center,"use_serial_batch_fields":1,"batch_no":second_batch})
                d.insert(ignore_permissions=True);d.submit()
                second_receipt=d.name
                second_allocation=allocate(items[0],d.name,[(locs[0],2)])
                mixed_id=str(uuid4())
                with patch.object(reserved,"enabled",return_value=True):
                    opened=tracked_api.open_reserved_count(mixed_id,items[0],wh,"mixed-device")
                base=opened["baseline"]
                events=[]
                for b,l,n in ((batch,locs[1],1),(batch,locs[0],1),(second_batch,locs[0],3)):
                    events.append({"event_id":str(uuid4()),"baseline_sha256":base["sha256"],"item":items[0],"warehouse":wh,
                        "location":l,"batch":b,"serial":"","uom":source.stock_uom,"quantity":str(n),"expected_previous":"0","action":"ADD","reason":""})
                tracked_api.sync(mixed_id,wh,events)
                tracked_api.finalize(mixed_id,wh,[e["event_id"] for e in events],0)
                with patch.object(tracked,"_access",return_value=reviewer),patch.object(redistribution,"active_employee",return_value=SimpleNamespace(name=employee)):
                    preview=desk_review.review(mixed_id,wh);md=preview["plan_digest"]
                    desk_review.decide(mixed_id,wh,str(uuid4()),md,"Reviewed","Synthetic mixed count")
                    aid2=str(uuid4())
                    try:mixed.rehearse(mixed_id,wh,aid2,md)
                    except ValueError as exc:assert "approval required" in str(exc),str(exc)
                    else:raise AssertionError("Unapproved mixed close accepted")
                    for rates in ({},{second_batch:10}):
                        try:mixed.approve(mixed_id,wh,aid2,md,expense,center,rates,"Verified mixed costs")
                        except ValueError:pass
                        else:raise AssertionError("Missing or incorrect mixed rate accepted")
                    args=(mixed_id,wh,aid2,md,expense,center,{second_batch:20},"Verified mixed costs")
                    assert not mixed.approve(*args)["replayed"]
                    assert mixed.approve(*args)["replayed"]
                    try:mixed.approve(*args[:-1],"Different reason")
                    except ValueError:pass
                    else:raise AssertionError("Conflicting mixed UUID accepted")
                    checks.append("mixed_adjustment_exact_approval_and_rate")
                    sleep(1.1)
                    r=mixed.rehearse(mixed_id,wh,aid2,md)
                    assert (r["original_qty"],r["adjusted_qty"],r["restored_qty"])==(5,5,5),r
                    assert (r["original_value"],r["adjusted_value"],r["restored_value"])==(70,80,70),r
                    assert [v["kind"] for v in r["native_vouchers"]]==["transfer","issue","receipt"]
                    for v in r["native_vouchers"]:
                        assert not frappe.db.exists("Stock Entry",v["voucher"])
                        assert not frappe.db.exists("GL Entry",{"voucher_type":"Stock Entry","voucher_no":v["voucher"]})
                        for k,dt in (("pick_list","Pick List"),("location_transfer","Location Transfer"),("allocation","Storage Allocation")):
                            if k in v:assert not frappe.db.exists(dt,v[k])
                    checks.append("actual_atomic_mixed_transfer_issue_receipt_and_reversal")
                    for failure in ("transfer","issue","receipt","reversal"):
                        sleep(1.1)
                        try:mixed.rehearse(mixed_id,wh,aid2,md,fail_after=failure)
                        except RuntimeError as exc:assert "Injected mixed" in str(exc),str(exc)
                        else:raise AssertionError("Mixed failure injection accepted")
                        assert ownership(items[0],wh)["warehouse_qty"]==5
                        assert frappe.db.get_value(reserved.DOCTYPE,mixed_id,"reservation_state")=="Active"
                        assert desk_review.review(mixed_id,wh)["plan_digest"]==md
                    checks.append("mixed_all_four_failure_points_rollback_and_reservation")
                    frappe.db.savepoint("pcv2_mixed_persistent")
                    try:
                        with patch.object(persistent,"enabled",return_value=True):
                            for failure in ("publication","release"):
                                sleep(1.1)
                                try:mixed._execute(mixed_id,wh,aid2,md,persistent=True,fail_after=failure)
                                except RuntimeError as exc:assert "Injected mixed" in str(exc),str(exc)
                                else:raise AssertionError("Mixed persistent failure accepted")
                                assert not frappe.db.exists(pub.PUBLICATION,mixed_id)
                                assert frappe.db.get_value(reserved.DOCTYPE,mixed_id,"reservation_state")=="Active"
                                assert ownership(items[0],wh)["warehouse_qty"]==5
                                assert desk_review.review(mixed_id,wh)["plan_digest"]==md
                            checks.append("mixed_publication_and_release_failures_rollback")
                            sleep(1.1)
                            with patch.object(desk,"enabled",return_value=True),patch.object(desk,"posting_enabled",return_value=True):
                                dashboard=desk.detail(mixed_id,wh)
                                assert dashboard["route"]=="mixed" and dashboard["can_close"] and dashboard["approval"]["record_id"]==aid2,dashboard
                                closed=desk.close(mixed_id,wh,"mixed",md,aid2,confirm=True)
                                dashboard=desk.detail(mixed_id,wh)
                                assert dashboard["publication"]["state"]=="Closed" and dashboard["can_cancel"]
                                assert len(dashboard["publication"]["native_vouchers"])==3
                            checks.append("tracked_desk_mixed_preview_and_close")
                            sha=closed["publication_sha256"]
                            assert closed["state"]=="Closed" and closed["reservation_released"] and len(closed["native_vouchers"])==3
                            assert frappe.db.get_value(reserved.DOCTYPE,mixed_id,"reservation_state")=="Released"
                            def mixed_readers(restored):
                                expected={locs[1]:3,locs[0]:2} if restored else {locs[1]:1,locs[0]:4}
                                expected_b1={locs[1]:3} if restored else {locs[0]:1,locs[1]:1}
                                expected_b2={locs[0]:2 if restored else 3}
                                st=op.read(items[0],wh)
                                assert op.locations(st)==expected and op.locations(st,batch)==expected_b1 and op.locations(st,second_batch)==expected_b2
                                assert {r.location:r.available_qty for r in pick_qty(items[0],wh)}==expected
                                assert {l:q for (i,l,u),q in capacity_qty(wh).items() if i==items[0]}==expected
                                assert {r.location:r.quantity for r in report_qty(wh) if r.item_code==items[0]}==expected
                                for l in locs:
                                    for identity,quantities in ((batch,expected_b1),(second_batch,expected_b2)):
                                        assert scan_qty(items[0],wh,l,identity)==quantities.get(l,0)
                                        assert transfer_qty(frappe.get_doc("Item",items[0]),wh,frappe.get_doc("Storage Location",l),identity)==quantities.get(l,0)
                            mixed_readers(False)
                            assert Decimal(str(pub.read(mixed_id)["balance"]["stock_value"]))==80
                            retry=persistent.close_mixed_local(mixed_id,wh,aid2,md)
                            assert retry["replayed"] and retry["native_vouchers"]==closed["native_vouchers"]
                            try:persistent.close_mixed_local(mixed_id,wh,str(uuid4()),md)
                            except ValueError:pass
                            else:raise AssertionError("Conflicting mixed approval retry accepted")
                            from qcmc_logic.physical_count_tracked_mixed_publication_v2 import refs as native_refs
                            mp,_=pub._load(pub.PUBLICATION,mixed_id)
                            with patch.object(registry,"_enabled",return_value=False):
                                mixed_readers(False)
                                assert len(native_refs(mp))==6
                                for dt,n,k in native_refs(mp):
                                    try:pub.guard_native_cancel(frappe.get_doc(dt,n),"before_cancel")
                                    except frappe.ValidationError:pass
                                    else:raise AssertionError("Unprotected mixed document")
                            checks.append("persistent_mixed_close_readers_exact_retry_and_native_guards")
                            try:persistent.cancel_local(mixed_id,wh,sha,"Synthetic mixed reversal failure",fail_after_reverse=True)
                            except RuntimeError as exc:assert "Injected persistent tracked reversal failure" in str(exc)
                            else:raise AssertionError("Mixed cancellation failure accepted")
                            mixed_readers(False)
                            assert not frappe.db.exists(pub.RESTORATION,mixed_id)
                            checks.append("persistent_mixed_reversal_failure_preserves_closed_state")
                            cancelled=persistent.cancel_local(mixed_id,wh,sha,"Synthetic mixed cancellation")
                            assert cancelled["state"]=="Cancelled"
                            mixed_readers(True)
                            assert Decimal(str(pub.read(mixed_id)["balance"]["stock_value"]))==70
                            assert persistent.cancel_local(mixed_id,wh,sha,"Synthetic mixed cancellation")["replayed"]
                            assert pub.excluded_allocations(items[0],wh)=={mp["receipts"][0]["footprint"]["allocation_row"]}
                            assert pub.excluded_allocations(items[0],wh,transfers=True)=={mp["transfers"][0]["footprint"]["location_transfer"]}
                            frappe.db.savepoint("pcv2_mixed_missing_restoration")
                            try:
                                frappe.db.delete(pub.RESTORATION,{"name":mixed_id})
                                try:ownership(items[0],wh)
                                except ValueError:pass
                                else:raise AssertionError("Missing mixed restoration accepted")
                            finally:frappe.db.rollback(save_point="pcv2_mixed_missing_restoration")
                            mixed_readers(True)
                            checks.append("persistent_mixed_cancellation_restores_all_readers_and_audits")
                    finally:frappe.db.rollback(save_point="pcv2_mixed_persistent")
                    assert not frappe.db.exists(pub.PUBLICATION,mixed_id) and not frappe.db.exists(pub.RESTORATION,mixed_id)
                    assert frappe.db.get_value(reserved.DOCTYPE,mixed_id,"reservation_state")=="Active"
                    desk_review.decide(mixed_id,wh,str(uuid4()),md,"Reviewed","Superseding mixed decision")
                    try:mixed.rehearse(mixed_id,wh,aid2,md)
                    except ValueError as exc:assert "approval stale" in str(exc),str(exc)
                    else:raise AssertionError("Superseded mixed approval accepted")
                    checks.append("mixed_approval_stale_after_review_decision")
            finally:frappe.db.rollback(save_point="pcv2_mixed_fixture")
            assert not frappe.db.exists("Batch",second_batch)
            assert not frappe.db.exists("Stock Entry",second_receipt)
            assert not frappe.db.exists("Storage Allocation",second_allocation)
            assert not frappe.db.exists(tracked.SESSION,mixed_id)
            assert not frappe.db.exists(reserved.DOCTYPE,mixed_id)
            assert not frappe.db.exists(excess.DOCTYPE,{"capture_session":mixed_id})
        doc=frappe.new_doc("Stock Reconciliation")
        doc.company,doc.set_warehouse,doc.purpose=ref.company,wh,"Stock Reconciliation"
        doc.custom_physical_count=1;doc.workflow_state="Draft";doc.posting_date,doc.posting_time=nowdate(),nowtime()
        doc.expense_account,doc.cost_center=ref.expense_account,ref.cost_center
        # A V2 draft begins without native tracked reconciliation rows.
        # The separate scope selection must reject tracked items atomically.
        doc.insert(ignore_permissions=True);parent=doc.name
        sleep(1.1)
        with patch.object(registry,"_enabled",return_value=True):
            for item in items:
                try: lifecycle.start(parent,wh,"Partial Count",[{"item":item}])
                except ValueError as exc: assert "Batch/serial projection" in str(exc),str(exc)
                else: raise AssertionError("Tracked scope bypassed existing posting restrictions")
                assert not frappe.db.exists(registry.DOCTYPE,parent)
                assert not frappe.db.exists(baseline.DOCTYPE,{"reservation":parent})
        checks.append("tracked_count_start_remains_fail_closed")
    finally:
        frappe.db.rollback()
    assert all(not frappe.db.exists("Item",i) and not frappe.db.exists("Stock Ledger Entry",{"item_code":i}) for i in items)
    assert all(not frappe.db.exists("Serial No",s) for s in serials)
    assert not frappe.db.exists("Batch",batch)
    assert all(not frappe.db.exists("Stock Entry",d) and not frappe.db.exists("GL Entry",{"voucher_type":"Stock Entry","voucher_no":d}) for d in receipts)
    assert not frappe.db.exists("Stock Reconciliation",parent)
    assert not frappe.db.exists(tracked.SESSION,sid)
    assert not frappe.db.exists(tracked.SESSION,stale_id)
    assert not frappe.db.exists(tracked.SESSION,rid)
    assert not frappe.db.exists(tracked.SESSION,diag)
    assert not frappe.db.exists(tracked.SESSION,batch_rid)
    assert not frappe.db.exists(reserved.DOCTYPE,batch_rid)
    assert not frappe.db.exists(excess.DOCTYPE,{"capture_session":batch_rid})
    assert not frappe.db.exists(tracked.EVENT,{"capture_session":batch_rid})
    assert not frappe.db.exists(reserved.DOCTYPE,rid)
    assert not frappe.db.exists(tracked.EVENT,{"capture_session":rid})
    assert not frappe.db.exists(tracked.EVENT,{"capture_session":sid})
    assert not frappe.db.exists(review_service.CORRECTION,{"capture_session":sid})
    assert not frappe.db.exists(review_service.DECISION,{"capture_session":sid})
    assert all(not frappe.db.exists("Storage Allocation",a) for a in (a1,a2,bad,explicit))
    assert all(not frappe.db.exists("Location Transfer",n) for n in moves+native_moves)
    assert not frappe.db.exists("Serial No",items[1]+"-3")
    assert all(not frappe.db.exists("Pick List",n) for n in picks)
    return {"passed":len(checks),"checks":checks,"rollback_verified":True,"tracked_posting_enabled":False}
