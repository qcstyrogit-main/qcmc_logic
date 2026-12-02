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
