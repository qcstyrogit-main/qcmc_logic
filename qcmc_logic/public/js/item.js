frappe.ui.form.on("Item", {
	setup(frm) {
		frm.set_query("custom_eps_process_main_item", () => {
			return {
				filters: {
					custom_is_eps_process_main_item: 1,
					disabled: 0,
				},
			};
		});
	},

	refresh(frm) {
		if (frm.is_new() || !frm.doc.is_stock_item) return;
		frm.add_custom_button(__("Material Scanner QR"), () => {
			open_material_scanner_qr_dialog(frm);
		}, __("Scanner"));
        if(frm.doc.has_batch_no||frm.doc.has_serial_no){
            const item=frm.doc.name;
            qcmc_tracked_review_call("available").then(ok=>{if(ok&&frm.doc.name===item)frm.add_custom_button(__("Tracked Count Review"),()=>qcmc_tracked_review_select(frm),__("Scanner"));}).catch(()=>{});
            qcmc_tracked_desk_call("available").then(ok=>{if(ok&&frm.doc.name===item)frm.add_custom_button(__("Tracked Count Dashboard"),()=>qcmc_tracked_desk_select(frm),__("Scanner"));}).catch(()=>{});
        }
	},

	custom_is_eps_process_main_item(frm) {
		if (cint(frm.doc.custom_is_eps_process_main_item)) {
			frm.set_value("custom_eps_process_main_item", "");
		}
	},

	validate(frm) {
		if (
			frm.doc.custom_eps_process_main_item
			&& frm.doc.custom_eps_process_main_item === frm.doc.name
		) {
			frappe.throw(__("EPS Process Main Item cannot point to the same Item."));
		}
	},
});


async function qcmc_tracked_review_call(method,args={}) {
    return (await frappe.call({method:"qcmc_logic.api.physical_count_tracked_review_v2."+method,args,freeze:true})).message;
}
function qcmc_tracked_review_uuid(){
    const bytes=crypto.getRandomValues(new Uint8Array(16));
    bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
    const h=Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
    return [h.slice(0,8),h.slice(8,12),h.slice(12,16),h.slice(16,20),h.slice(20)].join("-");
}
function qcmc_tracked_review_select(frm){
    const d=new frappe.ui.Dialog({title:__("Tracked Count Review"),fields:[
        {fieldtype:"Link",options:"Warehouse",fieldname:"warehouse",label:__("Warehouse"),reqd:1}
    ],primary_action_label:__("Find Finalized Sessions"),async primary_action(v){
        const sessions=await qcmc_tracked_review_call("sessions",{item:frm.doc.name,warehouse:v.warehouse});
        if(!sessions.length){frappe.msgprint(__("No finalized sessions available for independent review."));return;}
        d.hide();
        const list=new frappe.ui.Dialog({title:__("Select Tracked Session"),fields:[
            {fieldtype:"Select",fieldname:"session_id",label:__("Session ID"),options:sessions.map(s=>s.name),reqd:1}
        ],primary_action_label:__("Open Review"),async primary_action(s){
            list.hide();await qcmc_tracked_review_show(s.session_id,v.warehouse);
        }});
        list.show();
    }});d.show();
}
async function qcmc_tracked_review_show(session_id,warehouse){
    const args={session_id,warehouse};
    const r=await qcmc_tracked_review_call("review",args);
    const esc=v=>frappe.utils.escape_html(String(v??"—"));
    const body=r.details.map(x=>"<tr>"+[x.batch,x.serial,x.location,x.book,x.original,x.effective,x.variance].map(v=>"<td>"+esc(v)+"</td>").join("")+"</tr>").join("");
    const valuation=r.plan.valuation_preview||{};
    const costRows=(valuation.identities||[]).filter(x=>x.contract||x.status!=="No warehouse quantity adjustment").map(x=>"<tr><td>"+esc(x.batch||x.serial)+"</td><td>"+esc(x.status)+"</td><td>"+esc(x.contract?.rate)+"</td><td>"+esc(x.contract?.value_delta)+"</td></tr>").join("");
    const costs=costRows?"<div class='table-responsive'><table class='table table-bordered'><thead><tr><th>Identity</th><th>Valuation status</th><th>Unit cost</th><th>Estimated value adjustment</th></tr></thead><tbody>"+costRows+"</tbody></table></div>":valuation.reason?"<p>Valuation unavailable: "+esc(valuation.reason)+"</p>":"";
    const html="<p><strong>"+esc(r.item)+"</strong> | "+esc(r.warehouse)+"</p><p>Status: "+esc(r.review_status)+" | Baseline current: "+esc(r.baseline_current)+"</p>"+
        "<p>Shortage: "+esc(r.plan.shortage_qty)+" | Excess: "+esc(r.plan.excess_qty)+" | Redistribution: "+esc(r.plan.redistribution_qty)+" | Net: "+esc(r.plan.net_qty)+"</p>"+
        "<div class='table-responsive'><table class='table table-bordered'><thead><tr><th>Batch</th><th>Serial</th><th>Location</th><th>Book</th><th>Original</th><th>Effective</th><th>Variance</th></tr></thead><tbody>"+body+"</tbody></table></div>"+
        costs+"<p>Diagnostic only. Verified estimates do not authorize native tracked posting. Corrections: "+esc(r.corrections.length)+" | Review decisions: "+esc(r.decision_history.length)+"</p>";
    const d=new frappe.ui.Dialog({title:__("Tracked Count — Cost Accounting"),size:"extra-large",fields:[{fieldtype:"HTML",fieldname:"review",options:html}],
        primary_action_label:__("Done"),primary_action(){d.hide();}});
    d.show();
    if(!r.baseline_current)return;
    d.add_custom_action(__("Record Correction"),()=>{
        d.hide();
        const id=qcmc_tracked_review_uuid();
        const edit=new frappe.ui.Dialog({title:__("Append Tracked Count Corrections"),size:"extra-large",fields:[
            {fieldtype:"HTML",fieldname:"help",options:"<p>Enter exact batch/serial/location. Expected quantity must match the current effective count; leave blank only for a new location. To move a serial, enter zero at the previous location and one at the new location in the same correction.</p>"},
            {fieldtype:"Table",fieldname:"changes",label:__("Correction rows"),in_place_edit:true,reqd:1,fields:[
                {fieldtype:"Data",fieldname:"batch",label:__("Batch"),in_list_view:1},
                {fieldtype:"Data",fieldname:"serial",label:__("Serial"),in_list_view:1},
                {fieldtype:"Link",options:"Storage Location",fieldname:"location",label:__("Location"),reqd:1,in_list_view:1,get_query:()=>({filters:{custom_warehouse:warehouse,disabled:0,is_group:0}})},
                {fieldtype:"Data",fieldname:"expected",label:__("Expected"),in_list_view:1},
                {fieldtype:"Data",fieldname:"corrected",label:__("Corrected"),reqd:1,in_list_view:1}
            ],data:[]},
            {fieldtype:"Small Text",fieldname:"reason",label:__("Evidence and reason"),reqd:1}
        ],primary_action_label:__("Save correction"),async primary_action(v){
            edit.disable_primary_action();
            try{
                await qcmc_tracked_review_call("correct",{...args,record_id:id,expected_digest:r.plan_digest,reason:v.reason,
                    changes:JSON.stringify(v.changes.map(c=>({batch:c.batch||"",serial:c.serial||"",location:c.location,expected:c.expected==null||c.expected===""?null:c.expected,corrected:c.corrected})))});
                edit.hide();await qcmc_tracked_review_show(session_id,warehouse);
            }finally{edit.enable_primary_action();}
        }});edit.show();
    });
    d.add_custom_action(__("Record Review Decision"),()=>{
        d.hide();
        const id=qcmc_tracked_review_uuid();
        const decision=new frappe.ui.Dialog({title:__("Diagnostic Review Decision"),fields:[
            {fieldtype:"Select",fieldname:"decision",label:__("Decision"),options:["Reviewed","Investigation Required"],reqd:1},
            {fieldtype:"Small Text",fieldname:"reason",label:__("Reason"),reqd:1}
        ],primary_action_label:__("Record decision"),async primary_action(v){
            decision.disable_primary_action();
            try{await qcmc_tracked_review_call("decide",{...args,record_id:id,expected_digest:r.plan_digest,...v});decision.hide();await qcmc_tracked_review_show(session_id,warehouse);}
            finally{decision.enable_primary_action();}
        }});decision.show();
    });
}


async function qcmc_tracked_desk_call(method,args={}){
    return (await frappe.call({method:"qcmc_logic.api.physical_count_tracked_desk_v2."+method,args,freeze:true})).message;
}
function qcmc_tracked_desk_select(frm){
    const d=new frappe.ui.Dialog({title:__("Tracked Count Dashboard"),fields:[{fieldtype:"Link",options:"Warehouse",fieldname:"warehouse",label:__("Warehouse"),reqd:1}],primary_action_label:__("Find counts"),async primary_action(v){
        d.disable_primary_action();
        try{
            const rows=await qcmc_tracked_desk_call("sessions",{item:frm.doc.name,warehouse:v.warehouse});
            if(!rows.length){frappe.msgprint(__("No sessions available for independent review."));return;}
            d.hide();
            const list=new frappe.ui.Dialog({title:__("Select count"),fields:[{fieldtype:"Select",fieldname:"session_id",label:__("Count session"),options:rows.map(r=>({value:r.name,label:r.capture_state+" | "+r.opened_at+" | "+r.name})),reqd:1}],primary_action_label:__("Open dashboard"),async primary_action(s){list.hide();await qcmc_tracked_desk_show(s.session_id,v.warehouse);}});
            list.show();
        }finally{d.enable_primary_action();}
    }});d.show();
}
async function qcmc_tracked_desk_show(session_id,warehouse){
    const args={session_id,warehouse};
    const r=await qcmc_tracked_desk_call("detail",args);
    const esc=v=>frappe.utils.escape_html(String(v??"—"));
    const table=(heads,rows)=>"<div class='table-responsive'><table class='table table-bordered table-sm'><thead><tr>"+heads.map(h=>"<th>"+esc(h)+"</th>").join("")+"</tr></thead><tbody>"+rows.map(row=>"<tr>"+row.map(v=>"<td>"+esc(v)+"</td>").join("")+"</tr>").join("")+"</tbody></table></div>";
    let html="<h4>"+esc(r.item)+"</h4><p>"+esc(warehouse)+" | Counter: "+esc(r.counter)+"</p><p>Capture: "+esc(r.capture_state)+" | Reservation: "+esc(r.reservation_state)+" | Route: "+esc(r.route)+"</p>";
    if(!r.posting_enabled)html+="<p class='text-muted'>Posting disabled. Review and investigation only.</p>";
    if(r.blockers.length)html+="<div class='alert alert-warning'>"+r.blockers.map(esc).join("<br>")+"</div>";
    if(r.progress)html+="<p>Acknowledged events: "+esc(r.progress.event_count)+" | Missing baseline counts: "+esc(r.progress.missing_count)+"</p>";
    if(r.review){
        const plan=r.review.plan;
        html+="<p>Review: "+esc(r.review.review_status)+" | Shortage: "+esc(plan.shortage_qty)+" | Excess: "+esc(plan.excess_qty)+" | Redistribution: "+esc(plan.redistribution_qty)+"</p>";
        html+=table(["Batch","Serial","Location","Book","Original","Effective","Variance"],r.review.details.map(x=>[x.batch,x.serial,x.location,x.book,x.original,x.effective,x.variance]));
        html+=table(["Type","Identity","Location / source","Destination","Quantity"],Object.entries(plan.identity_adjustments).filter(([k,v])=>Array.isArray(v)).flatMap(([k,rows])=>rows.map(x=>[k,x.batch||x.serial,x.location||x.source,x.target,x.qty])));
        if(r.approval)html+="<p>Valuation approval: "+esc(r.approval.record_id)+" | Reviewer: "+esc(r.approval.reviewer)+"</p>";
    }
    if(r.investigation)html+=table(["Observation","Identity","Location","Quantity","Evidence","Decision"],r.investigation.observations.map(x=>[x.observation.record_id,x.observation.batch||x.observation.serial,x.observation.location,x.observation.qty,x.evidence.status,x.decision?.decision]));
    if(r.acquisition)html+="<p>Acquisition approval: "+esc(r.acquisition.record_id)+" | Approved rate: "+esc(r.acquisition.rate)+" | Evidence: "+esc(r.acquisition.acquisition_reference)+"</p>";
    if(r.publication){
        html+="<h5>"+esc(r.publication.state)+"</h5><p>"+(r.route==="zero"?"Zero-adjustment audit: ":"Publication: ")+esc(r.publication.publication_sha256)+(r.route==="zero"?" | No stock or financial vouchers":" | Latest generation: "+esc(r.latest_generation))+"</p>";
        if(r.route==="zero"){
            html+="<p>Reviewed by: "+esc(r.publication.audit.actor)+" | Review decision: "+esc(r.publication.audit.review_decision_id)+"</p>";
            html+=table(["Batch","Serial","Location","Book","Original","Effective","Variance"],r.publication.audit.details.map(x=>[x.batch,x.serial,x.location,x.book,x.original,x.effective,x.variance]));
            if(r.publication.cancellation)html+="<p>Audit cancelled: "+esc(r.publication.cancellation.reason)+"</p>";
        }
        html+=table(["Checkpoint","Warehouse quantity","Stock value"],[["Before",r.before.warehouse_qty,r.before.stock_value],["After",r.after.warehouse_qty,r.after.stock_value]]);
        html+=table(["Stock Entry","Pick List","Storage Allocation","Location Transfer"],r.publication.native_vouchers.map(v=>[v.voucher,v.pick_list,v.allocation,v.location_transfer]));
    }
    const d=new frappe.ui.Dialog({title:__("Tracked Count Dashboard"),size:"extra-large",fields:[{fieldtype:"HTML",fieldname:"summary",options:html}],primary_action_label:__("Done"),primary_action(){d.hide();}});
    d.show();
    const refresh=async()=>{d.hide();await qcmc_tracked_desk_show(session_id,warehouse);};
    const form=(title,fields,action,label)=>{const edit=new frappe.ui.Dialog({title,fields,primary_action_label:label||__("Save"),async primary_action(v){edit.disable_primary_action();try{await action(v);edit.hide();await refresh();}finally{edit.enable_primary_action();}}});edit.show();};
    const accountFields=()=>[{fieldtype:"Link",options:"Account",fieldname:"expense_account",label:__("Expense Account"),reqd:1,get_query:()=>({filters:{root_type:"Expense",is_group:0,disabled:0}})},{fieldtype:"Link",options:"Cost Center",fieldname:"cost_center",label:__("Cost Center"),reqd:1,get_query:()=>({filters:{is_group:0,disabled:0}})}];
    const reasonField={fieldtype:"Small Text",fieldname:"reason",label:__("Documented reason"),reqd:1};
    if(r.review&&r.review.baseline_current){
        d.add_custom_action(__("Review and corrections"),()=>{d.hide();qcmc_tracked_review_show(session_id,warehouse);});
        if(r.review.review_status==="Reviewed"&&["receipt","mixed"].includes(r.route)){
            d.add_custom_action(__("Approve valuation"),()=>{
                const id=qcmc_tracked_review_uuid(),excesses=r.review.plan.identity_adjustments.excesses;
                const batches=[...new Set(excesses.map(x=>x.batch))];
                if(batches.some(b=>!b)){frappe.msgprint(__("Serial excess requires identity investigation."));return;}
                form(__("Approve exact valuation"),[...accountFields(),...batches.map((b,i)=>({fieldtype:"Data",fieldname:"rate_"+i,label:__("Rate — {0}",[b]),reqd:1})),reasonField],v=>{
                    const rates=Object.fromEntries(batches.map((b,i)=>[b,v["rate_"+i]]));
                    const common={...args,record_id:id,expected_digest:r.review.plan_digest,expense_account:v.expense_account,cost_center:v.cost_center,reason:v.reason};
                    return r.route==="receipt"?qcmc_tracked_review_call("approve_excess",{...common,batch:batches[0],rate:rates[batches[0]]}):qcmc_tracked_desk_call("approve_mixed",{...common,rates:JSON.stringify(rates)});
                },__("Approve"));
            });
        }
    }
    if(r.investigation?.observations.length){
        const obs=r.investigation.observations;
        const select={fieldtype:"Select",fieldname:"observation_id",label:__("Observation"),reqd:1,options:obs.map(x=>({value:x.observation.record_id,label:(x.observation.batch||x.observation.serial)+" | "+x.evidence.status}))};
        d.add_custom_action(__("Investigate identity"),()=>{
            const id=qcmc_tracked_review_uuid();
            form(__("Independent investigation"),[select,{fieldtype:"Select",fieldname:"decision",label:__("Decision"),options:["Erroneous observation","Potential excess","Investigation required"],reqd:1},reasonField,{fieldtype:"Data",fieldname:"proposed_rate",label:__("Proposed rate (potential excess only)")},{fieldtype:"Data",fieldname:"source_reference",label:__("Comparable Stock Ledger Entry")}],v=>{
                const o=obs.find(x=>x.observation.record_id===v.observation_id);
                return qcmc_tracked_review_call("decide_unknown_identity",{...args,record_id:id,observation_id:v.observation_id,expected_evidence_sha256:o.evidence.evidence_sha256,decision:v.decision,reason:v.reason,...(v.decision==="Potential excess"?{proposed_rate:v.proposed_rate,source_reference:v.source_reference}:{})});
            });
        });
        const proposed=obs.filter(x=>x.decision?.decision==="Potential excess");
        if(proposed.length)d.add_custom_action(__("Approve acquisition"),()=>{
            const id=qcmc_tracked_review_uuid();
            form(__("Independent acquisition attestation"),[{...select,options:proposed.map(x=>({value:x.observation.record_id,label:x.observation.batch||x.observation.serial}))},...accountFields(),{fieldtype:"Data",fieldname:"acquisition_reference",label:__("Separate acquisition document reference"),reqd:1},{fieldtype:"Small Text",fieldname:"acquisition_explanation",label:__("Verified acquisition evidence and explanation"),reqd:1}],v=>{
                const o=proposed.find(x=>x.observation.record_id===v.observation_id);
                return qcmc_tracked_desk_call("approve_acquisition",{...args,record_id:id,decision_id:o.decision.record_id,...v});
            },__("Approve acquisition"));
        });
    }
    if(r.capture_state==="Abandoned"&&r.reservation_state==="Released")d.add_custom_action(__("View lost scanner recovery audit"),async()=>{
        const result=(await frappe.call({method:"qcmc_logic.api.physical_count_tracked_recovery_v2.lost_device_preview",args,freeze:true})).message;
        if(!result.audit){frappe.msgprint(__("No dedicated lost scanner recovery audit exists for this count."));return;}
        const a=result.audit,e=a.evidence;
        frappe.msgprint({title:__("Lost scanner recovery audit"),message:"<p>Manager: "+esc(a.manager)+" | Original device: "+esc(e.device_label)+"</p><p>Preserved count events: "+esc(e.event_ids.length)+" | Original state: "+esc(e.capture_state)+"</p><p>"+esc(a.reason)+"</p><p>Audit checksum: "+esc(result.audit_sha256)+"</p>"});
    });
    if(r.reservation_state==="Active"&&["Open","Finalized"].includes(r.capture_state))d.add_custom_action(__("Lost scanner recovery"),async()=>{
        const method="qcmc_logic.api.physical_count_tracked_recovery_v2.";
        const preview=(await frappe.call({method:method+"lost_device_preview",args,freeze:true})).message;
        if(!preview.can_recover){frappe.msgprint({title:__("Recovery blocked"),message:(preview.blockers||[]).map(esc).join("<br>")||__("Count already recovered.")});return;}
        const e=preview.evidence;
        form(__("Release lost scanner count without posting"),[
            {fieldtype:"HTML",fieldname:"evidence",options:"<p>Original device: "+esc(e.device_label)+" | Acknowledged events: "+esc(e.event_ids.length)+"</p><p>Original count and binding are retained. Unsynchronized events cannot be assumed recovered. A replacement scanner must start a new count.</p>"},
            reasonField,{fieldtype:"Check",fieldname:"confirm",label:__("I acknowledge possible unsynchronized count loss and authorize abandonment without stock posting"),reqd:1}
        ],v=>frappe.call({method:method+"recover_lost_device",args:{...args,expected_sha256:preview.evidence_sha256,reason:v.reason,confirm:v.confirm},freeze:true}),__("Release without posting"));
    });
    if(r.can_close)d.add_custom_action(__("Close Inventory"),()=>{
        const a=r.acquisition||r.approval;
        const fields=[...(r.route==="shortage"?accountFields():[]),{fieldtype:"Check",fieldname:"confirm",label:r.route==="zero"?__("I confirm exact inventory match and authorize reservation release without stock posting"):__("I authorize the exact reviewed native adjustments and reservation release"),reqd:1}];
        form(__("Confirm inventory closing"),fields,v=>qcmc_tracked_desk_call("close",{...args,route:r.route,expected_digest:r.route==="unknown"?r.acquisition_sha256:r.review.plan_digest,approval_id:a?.record_id,...v}),__("Close Inventory"));
    });
    if(r.can_cancel)d.add_custom_action(__("Controlled cancellation"),()=>form(r.route==="zero"?__("Invalidate zero-adjustment closing audit"):__("Reverse inventory closing"),[reasonField,{fieldtype:"Check",fieldname:"confirm",label:r.route==="zero"?__("I authorize audit cancellation only; no stock reversal or reopening"):__("I authorize reversal of the exact published adjustments"),reqd:1}],v=>qcmc_tracked_desk_call("cancel",{...args,publication_sha256:r.publication.publication_sha256,...v}),__("Cancel closing")));
}

function open_material_scanner_qr_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Create Material Scanner QR — {0}", [frm.doc.name]),
		fields: [
			{
				fieldname: "quantity",
				fieldtype: "Float",
				label: __("Quantity"),
				default: frm.doc.custom_material_scanner_pack_qty,
				reqd: 1,
			},
			{
				fieldname: "uom",
				fieldtype: "Link",
				options: "UOM",
				label: __("UOM"),
				default: frm.doc.stock_uom,
				reqd: 1,
			},
			{
				fieldname: "batch_serial",
				fieldtype: frm.doc.has_batch_no ? "Link" : "Data",
				options: frm.doc.has_batch_no ? "Batch" : undefined,
				label: frm.doc.has_serial_no
					? __("Serial Number")
					: __("Batch / Serial (Optional)"),
				description: __("Leave blank when the Item does not require a batch or serial number."),
			},
		],
		primary_action_label: __("Generate QR"),
		primary_action: async (values) => {
			if (flt(values.quantity) <= 0) {
				frappe.msgprint(__("Quantity must be greater than zero."));
				return;
			}
			const parts = [frm.doc.name, values.quantity, values.uom, values.batch_serial || ""];
			if (parts.some((value) => String(value).includes(";"))) {
				frappe.msgprint(__("Item, UOM, and batch/serial values cannot contain a semicolon."));
				return;
			}
			await show_material_scanner_qr(frm, parts.join(";"));
			dialog.hide();
		},
	});
	if (frm.doc.has_batch_no) {
		dialog.fields_dict.batch_serial.get_query = () => ({
			filters: { item: frm.doc.name, disabled: 0 },
		});
	}
	dialog.show();
}

async function show_material_scanner_qr(frm, payload) {
	const response = await frappe.call({
		method: "qcmc_logic.api.generate_code.generate_qr",
		args: { item_code: payload },
		freeze: true,
		freeze_message: __("Generating QR code..."),
	});
	if (!response.message) return;

	const item_code = frappe.utils.escape_html(frm.doc.name);
	const item_name = frappe.utils.escape_html(frm.doc.item_name || "");
	const escaped_payload = frappe.utils.escape_html(payload);
	const label_html = `<div style="text-align:center;padding:18px">
		<div style="font-size:20px;font-weight:700">${item_code}</div>
		<div style="font-size:13px;margin:4px 0 10px">${item_name}</div>
		<img src="${response.message}" alt="Material QR" style="width:260px;height:260px">
		<div style="font-family:monospace;font-size:13px;font-weight:700;margin-top:10px;overflow-wrap:anywhere">${escaped_payload}</div>
	</div>`;
	const qr_dialog = new frappe.ui.Dialog({
		title: __("Material Scanner QR — {0}", [frm.doc.name]),
		fields: [{ fieldtype: "HTML", fieldname: "qr", options: label_html }],
		primary_action_label: __("Print QR Label"),
		primary_action() {
			const print_window = window.open("", "_blank", "width=520,height=680");
			print_window.document.write(`<html><head><title>${item_code}</title></head><body>${label_html}<script>window.onload=function(){window.print();}<\/script></body></html>`);
			print_window.document.close();
		},
	});
	qr_dialog.show();
}
