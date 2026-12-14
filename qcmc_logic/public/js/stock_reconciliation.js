function qcmc_physical_count_key(row) {
    return [
        row.item_code || "",
        row.warehouse || "",
        row.location || row.inventory_location || row.inventory_location_id || "",
        row.batch_no || "",
        row.serial_no || "",
        row.uom || "",
        String(row.inventory_tag || "").trim(),
    ].join("\u001f");
}

function qcmc_latest_physical_count_rows(rows) {
	const latest = new Map();
	(rows || []).forEach((row, position) => {
		const key = qcmc_physical_count_key(row);
		const rank = `${row.submitted_at || row.counted_at || ""}|${String(row.idx || position).padStart(10, "0")}`;
		const current = latest.get(key);
		if (!current || rank >= current.rank) latest.set(key, { rank, row });
	});
	return Array.from(latest.values()).map((value) => value.row);
}

function qcmc_configure_physical_count_grid(frm, for_recon, show_calculation_fields) {
	const grid = frm.fields_dict.custom_physical_count_results?.grid;
	if (!grid) return;

	if (!grid._qcmc_original_get_data) {
		grid._qcmc_original_get_data = grid.get_data.bind(grid);
		grid.get_data = function (filter_field) {
			const data = grid._qcmc_original_get_data(filter_field) || [];
			if (frm.__qcmc_show_audit_history) return data;
			const effective_names = new Set(
				qcmc_latest_physical_count_rows(frm.doc.custom_physical_count_results || [])
					.map((row) => row.name)
			);
			return data.filter((row) => effective_names.has(row.name));
		};
	}

	grid.update_docfield_property("item_code", "read_only", !for_recon);
	grid.update_docfield_property("location", "read_only", !for_recon);
	grid.update_docfield_property("physical_count", "read_only", !for_recon);
	grid.update_docfield_property("cost_acct_cnt", "read_only", !for_recon);
	grid.set_column_disp("cost_acct_cnt", true);
	grid.update_docfield_property("location_name", "in_list_view", 1);
	grid.set_column_disp("location_name", true);
	grid.set_column_disp("variance", show_calculation_fields);
	grid.update_docfield_property("variance", "hidden", !show_calculation_fields);
	grid.cannot_add_rows = !for_recon;
	grid.cannot_delete_rows = true;
	grid.grid_pagination.page_index = 1;
	grid.refresh();
}

async function qcmc_check_items_location(frm) {
	const response = await frappe.call({
		method: "qcmc_logic.api.stock_reconciliation.check_items_location",
		args: { reconciliation_id: frm.doc.name },
		freeze: true,
		freeze_message: __("Checking Items Location..."),
	});
	const data = response.message || {};
	const escape = (value) => frappe.utils.escape_html(String(value ?? ""));
	const issue_statuses = new Set([
		"INVALID", "ITEM MISMATCH", "WRONG LOCATION", "NO PUTAWAY RULE", "OVER CAPACITY",
	]);
	const issues = (data.rows || []).filter((row) => issue_statuses.has(row.status));
	const rows = issues.map((row) => {
		return `<tr>
			<td><strong>${escape(row.item_code)}</strong><br><small>${escape(row.item_name)}</small></td>
			<td>${escape(row.storage_location)}<br><small>${escape(row.location_name)}</small></td>
			<td class="text-right">${escape(format_number(row.physical_count, null, 3))} ${escape(row.uom)}</td>
			<td><span class="indicator-pill red">${escape(row.status)}</span><br><small>${escape(row.message)}</small></td>
			<td>${escape(row.putaway_rule || "—")}<br><small>${row.priority == null ? "" : escape(__("Priority: {0}", [row.priority]))}</small></td>
		</tr>`;
	}).join("") || `<tr><td colspan="5" class="text-muted text-center">${__("No Item Location issues found.")}</td></tr>`;
	const report_html = `
		<div class="qcmc-item-location-issues-report">
			<h3 class="visible-print">${__("Item Location Issues")}</h3>
			<div class="mb-3 qcmc-report-summary">
				<b>${__("Stock Reconciliation")}:</b> ${escape(frm.doc.name || "")}<br>
				<b>${__("Warehouse")}:</b> ${escape(frm.doc.set_warehouse || "")}<br>
				<b>${__("Checked")}:</b> ${escape(data.checked_count || 0)} &nbsp; | &nbsp;
				<b class="text-danger">${__("Issues")}:</b> ${escape(issues.length)}
			</div>
			<div class="table-responsive"><table class="table table-bordered table-hover">
				<thead><tr><th>${__("Item")}</th><th>${__("Storage Location")}</th><th class="text-right">${__("Counted Quantity")}</th><th>${__("Issue")}</th><th>${__("Putaway Rule")}</th></tr></thead>
				<tbody>${rows}</tbody>
			</table></div>
		</div>`;
	const dialog = new frappe.ui.Dialog({
		title: __("Item Location Issues"),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "results", options: report_html }],
		primary_action_label: __("Print Issues"),
		primary_action() {
			const print_window = window.open("", "_blank", "width=1200,height=850");
			if (!print_window) {
				frappe.msgprint(__("Please allow pop-ups to print this report."));
				return;
			}
			const printed_at = frappe.datetime.str_to_user(frappe.datetime.now_datetime());
			print_window.document.write(`<!doctype html><html><head>
				<title>${escape(__("Item Location Issues — {0}", [frm.doc.name || ""]))}</title>
				<style>
					body{font-family:Arial,sans-serif;font-size:10px;color:#111;margin:0}
					h3{font-size:16px;margin:0 0 10px}.qcmc-report-summary{line-height:1.6;margin-bottom:12px}
					table{width:100%;border-collapse:collapse;table-layout:fixed}
					th,td{border:1px solid #888;padding:6px;vertical-align:top;overflow-wrap:anywhere}
					th{background:#eee;text-align:left}.text-right{text-align:right}
					.indicator-pill{font-weight:bold;color:#b42318}small{font-size:9px;color:#444}
					th:nth-child(1){width:18%}th:nth-child(2){width:20%}th:nth-child(3){width:12%}
					th:nth-child(4){width:32%}th:nth-child(5){width:18%}
					@page{size:A4 landscape;margin:10mm}
				</style></head><body>${report_html}
				<div style="margin-top:12px">${escape(__("Printed"))}: ${escape(printed_at)}</div>
				<script>window.onload=function(){window.print();}<\/script></body></html>`);
			print_window.document.close();
		},
	});
	dialog.show();
}

async function qcmc_load_reconciliation_review(frm) {
	if (frm.__qcmc_review_loading) return;
	frm.__qcmc_review_loading = true;
	try {
		const response = await frappe.call({
			method: "qcmc_logic.api.stock_reconciliation.get_pcount_reconciliation_review",
			args: { reconciliation_id: frm.doc.name },
		});
		frm.__qcmc_reconciliation_review = response.message || {};
	} finally {
		frm.__qcmc_review_loading = false;
	}
}

function qcmc_show_reconciliation_review(frm) {
	const review = frm.__qcmc_reconciliation_review || {};
	const rows = Array.from(new Map(
		(review.unscanned_balances || []).map((row) => [row.storage_location, row])
	).values());
	const body = rows.length
		? rows.reduce((markup, row, index) => {
			if (index % 2 === 0) markup += "<tr>";
			markup += `<td>${frappe.utils.escape_html(row.location_name || row.storage_location || "")}</td>`;
			if (index % 2 === 1 || index === rows.length - 1) {
				if (index === rows.length - 1 && rows.length % 2 === 1) markup += "<td></td>";
				markup += "</tr>";
			}
			return markup;
		}, "")
		: `<tr><td colspan="2" class="text-muted text-center">${__("No uncounted Storage Locations found.")}</td></tr>`;
	const report_html = `
		<div class="qcmc-unscanned-stock-report">
			<h3 class="visible-print">${__("Warehouse Stock With No Counts")}</h3>
			<div style="margin-bottom:12px">
				<b>${__("Stock Reconciliation")}:</b> ${frappe.utils.escape_html(frm.doc.name || "")}<br>
				<b>${__("Warehouse")}:</b> ${frappe.utils.escape_html(review.warehouse || "")}<br>
				<b>${__("Locations with no count")}:</b> ${review.location_without_count_count || 0}
			</div>
			<div class="table-responsive"><table class="table table-bordered">
				<thead><tr><th>${__("Storage Location")}</th><th>${__("Storage Location")}</th></tr></thead>
				<tbody>${body}</tbody>
			</table></div>
		</div>`;
	const dialog = new frappe.ui.Dialog({
		title: __("Existing Stock Not Counted"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "report", options: report_html }],
		primary_action_label: __("Print"),
		primary_action() {
			const print_window = window.open("", "_blank", "width=1100,height=800");
			if (!print_window) {
				frappe.msgprint(__("Please allow pop-ups to print this report."));
				return;
			}
			print_window.document.write(`<!doctype html><html><head><title>${frappe.utils.escape_html(frm.doc.name || "Physical Count Review")}</title>
				<style>body{font-family:Arial,sans-serif;font-size:11px;margin:24px}h3{margin:0 0 12px}table{width:100%;border-collapse:collapse}th,td{border:1px solid #999;padding:6px;text-align:left;width:50%}th{background:#eee}.text-right{text-align:right}@page{size:portrait;margin:12mm}</style>
				</head><body>${report_html}<div style="margin-top:18px">${__("Printed")}: ${frappe.datetime.str_to_user(frappe.datetime.now_datetime())}</div><script>window.onload=function(){window.print();}<\/script></body></html>`);
			print_window.document.close();
		},
	});
	dialog.show();
}

const qcmc_v2_manual_api = "qcmc_logic.api.physical_count_manual_v2.";

function qcmc_v2_uuid() {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, b => b.toString(16).padStart(2,"0")).join("");
    return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join("-");
}

async function qcmc_v2_call(method,args) {
    const response = await frappe.call({method:qcmc_v2_manual_api+method,args,freeze:true});
    return response.message || {};
}

function qcmc_v2_preview_dialog(frm, report, confirm_method, args, original_dialog) {
    const esc = v => frappe.utils.escape_html(String(v ?? ""));
    const errors = (report.errors || []).map(e =>
        "<tr><td>"+esc(e.row)+"</td><td>"+esc(e.message)+"</td></tr>").join("");
    const rows = (report.outcomes || []).map((e,i) =>
        "<tr><td>"+esc(e.row || i+1)+"</td><td>"+esc(e.identity?.item)+" / "+esc(e.identity?.location)+"</td><td>"+esc(e.stock_uom)+"</td><td>"+esc(e.previous)+"</td><td>"+esc(e.current)+
        "</td><td>"+esc(e.delta)+"</td><td>"+esc(e.replayed ? __("Already recorded") : __("New"))+"</td></tr>").join("");
    const dialog = new frappe.ui.Dialog({
        title: __("V2 Count Preview"), size:"large",
        fields:[{fieldtype:"HTML",fieldname:"preview",options:
            "<p>"+(report.valid ? __("Review the stock-UOM count changes before confirming.") :
                __("Import contains errors. Nothing has been saved."))+"</p>"+
            (errors ? "<table class='table table-bordered'><thead><tr><th>Row</th><th>Error</th></tr></thead><tbody>"+errors+"</tbody></table>" : "")+
            "<table class='table table-bordered'><thead><tr><th>Row</th><th>Item / Location</th><th>Stock UOM</th><th>Previous count</th><th>New count</th><th>Change</th><th>Status</th></tr></thead><tbody>"+rows+"</tbody></table>"}],
        ...(report.valid ? {primary_action_label:__("Confirm Counts"), async primary_action() {
            dialog.disable_primary_action();
            try {
                await qcmc_v2_call(confirm_method,{...args,preview_digest:report.preview_digest});
                dialog.hide();
                original_dialog.hide();
                frappe.show_alert({message:__("Count events recorded"),indicator:"green"});
                await frm.reload_doc();
            } finally { dialog.enable_primary_action(); }
        }} : {})
    });
    dialog.show();
}

function qcmc_v2_manual_dialog(frm) {
    const event_id = qcmc_v2_uuid();
    const dialog = new frappe.ui.Dialog({
        title: __("V2 Manual Physical Count"),
        fields:[
            {fieldname:"item",fieldtype:"Link",options:"Item",label:__("Item"),reqd:1,
                get_query:()=>({filters:{disabled:0,is_stock_item:1}})},
            {fieldname:"location",fieldtype:"Link",options:"Storage Location",label:__("Storage Location"),reqd:1,
                get_query:()=>({filters:{custom_warehouse:frm.doc.set_warehouse,disabled:0,is_group:0}})},
            {fieldname:"uom",fieldtype:"Link",options:"UOM",label:__("UOM"),reqd:1},
            {fieldname:"quantity",fieldtype:"Float",label:__("Quantity"),reqd:1},
            {fieldname:"expected_previous",fieldtype:"Float",label:__("Previous physical count (stock UOM)"),default:0,reqd:1},
            {fieldname:"action",fieldtype:"Select",label:__("Action"),options:["ADD","DEDUCT","RECOUNT"],default:"RECOUNT",reqd:1},
            {fieldname:"reason",fieldtype:"Small Text",label:__("Recount reason")},
            {fieldname:"tag",fieldtype:"Data",label:__("Inventory Tag")}
        ],
        primary_action_label:__("Preview"),
        async primary_action(values) {
            const args={reconciliation:frm.doc.name,row:JSON.stringify(values),event_id};
            dialog.disable_primary_action();
            try {
                const report=await qcmc_v2_call("manual_preview",args);
                qcmc_v2_preview_dialog(frm,report,"manual_confirm",args,dialog);
            } finally { dialog.enable_primary_action(); }
        }
    });
    dialog.show();
}

function qcmc_v2_excel_dialog(frm) {
    const dialog = new frappe.ui.Dialog({
        title: __("V2 Excel Physical Count Import"),
        fields:[{fieldtype:"HTML",fieldname:"upload",options:
            "<p>"+__("Select the completed .xlsx template (maximum 500 rows, 2 MB).")+"</p>"+
            "<input type='file' class='form-control qcmc-v2-file' accept='.xlsx'>"}],
        primary_action_label:__("Preview Import"),
        async primary_action() {
            const file=dialog.fields_dict.upload[String.fromCharCode(36)+"wrapper"].find("input")[0].files[0];
            if (!file || !file.name.toLowerCase().endsWith(".xlsx") || file.size>2*1024*1024) {
                frappe.msgprint(__("Select a valid .xlsx workbook up to 2 MB."));
                return;
            }
            dialog.disable_primary_action();
            try {
                const data=await new Promise((resolve,reject)=>{
                    const reader=new FileReader();
                    reader.onload=()=>resolve(String(reader.result).split(",")[1]);
                    reader.onerror=reject;
                    reader.readAsDataURL(file);
                });
                const args={reconciliation:frm.doc.name,workbook:data};
                const report=await qcmc_v2_call("excel_preview",args);
                qcmc_v2_preview_dialog(frm,report,"excel_confirm",args,dialog);
            } finally { dialog.enable_primary_action(); }
        }
    });
    dialog.show();
}

async function qcmc_v2_blind_sheet(frm) {
    const data=await qcmc_v2_call("blind_rows",{reconciliation:frm.doc.name});
    const esc=v=>frappe.utils.escape_html(String(v ?? ""));
    const body=(data.rows || []).map(r=>"<tr><td>"+esc(r.item)+"</td><td>"+esc(r.location)+
        "</td><td>"+esc(r.uom)+"</td><td></td><td></td></tr>").join("");
    const html="<h3>"+__("Blind Physical Count Sheet")+"</h3><p>"+esc(data.reconciliation)+
        " / "+esc(data.warehouse)+"</p><table class='table table-bordered'><thead><tr>"+
        "<th>Item</th><th>Storage Location</th><th>UOM</th><th>Actual Count</th><th>Remarks</th></tr></thead>"+
        "<tbody>"+body+Array.from({length:5},()=>"<tr><td></td><td></td><td></td><td></td><td></td></tr>").join("")+
        "</tbody></table><p>Counted by: ____________________ Date: ____________________</p>";
    const dialog=new frappe.ui.Dialog({title:__("Blind Count Sheet"),size:"extra-large",
        fields:[{fieldtype:"HTML",fieldname:"sheet",options:html}],
        primary_action_label:__("Print"),primary_action() {
            const win=window.open("","_blank","width=1100,height=850");
            if (!win) {frappe.msgprint(__("Allow pop-ups to print."));return;}
            win.document.write("<!doctype html><html><head><title>Blind Physical Count</title>"+
                "<style>body{font:12px Arial;margin:20px}table{width:100%;border-collapse:collapse}"+
                "td,th{border:1px solid #777;padding:8px;height:22px;text-align:left}thead{display:table-header-group}"+
                "tr{break-inside:avoid}@page{size:A4 landscape;margin:12mm}</style></head><body>"+html+
                "</body></html>");
            win.document.close();
            win.print();
        }});
    dialog.show();
}

async function qcmc_v2_location_inspection(frm) {
    const api="qcmc_logic.api.physical_count_location_inspection_v2.";
    const report=await frappe.call({method:"qcmc_logic.api.physical_count_dashboard_v2.dashboard",
        args:{reconciliation:frm.doc.name},freeze:true});
    const data=report.message?.location_inspections;
    if(!data){frappe.msgprint(__("Full Warehouse baseline required."));return;}
    const locations=[...new Set([...data.missing,...data.stale,...data.confirmed])].sort();
    if(!locations.length){frappe.msgprint(__("No undocumented locations require inspection."));return;}
    const id=qcmc_v2_uuid();
    const dialog=new frappe.ui.Dialog({title:__("Physical Location Inspection"),
        fields:[{fieldtype:"HTML",fieldname:"notice",options:"<p>Inspect the entire location. Record every actual item count before confirming Counted. Empty means no stock was found.</p>"},
            {fieldtype:"Select",fieldname:"location",label:__("Storage Location"),options:locations,reqd:1},
            {fieldtype:"Select",fieldname:"state",label:__("Inspection result"),options:["","Empty","Counted"],reqd:1},
            {fieldtype:"Small Text",fieldname:"reason",label:__("Physical inspection evidence / reason"),reqd:1}],
        primary_action_label:__("Confirm Inspection"),async primary_action(values){
            dialog.disable_primary_action();
            try{
                await frappe.call({method:api+"record",args:{reconciliation:frm.doc.name,inspection_id:id,...values},freeze:true});
                dialog.hide();frappe.show_alert({message:__("Inspection recorded"),indicator:"green"});
            }finally{dialog.enable_primary_action();}
        }});
    dialog.show();
}

async function qcmc_v2_manual_buttons(frm) {
    const response=await frappe.call({method:qcmc_v2_manual_api+"availability",
        args:{reconciliation:frm.doc.name}});
    if (!response.message?.available || frm.doc.docstatus!==0 || frm.doc.workflow_state!=="Draft") return;
    const group=__("Physical Count V2");
    frm.add_custom_button(__("Manual Count"),()=>qcmc_v2_manual_dialog(frm),group);
    const inspection=await frappe.call({method:"qcmc_logic.api.physical_count_location_inspection_v2.availability",
        args:{reconciliation:frm.doc.name}});
    if(inspection.message?.available)frm.add_custom_button(__("Inspect Empty Locations"),()=>qcmc_v2_location_inspection(frm),group);
    frm.add_custom_button(__("Import Excel"),()=>qcmc_v2_excel_dialog(frm),group);
    frm.add_custom_button(__("Print Blind Count Sheet"),()=>qcmc_v2_blind_sheet(frm),group);
    frm.add_custom_button(__("Download Count Template"),()=>{
        window.location.href="/api/method/"+qcmc_v2_manual_api+"template?reconciliation="+encodeURIComponent(frm.doc.name);
    },group);
}

const qcmc_v2_cost_api = "qcmc_logic.api.physical_count_cost_review_v2.";

async function qcmc_v2_cost_call(method,args) {
    const response=await frappe.call({method:qcmc_v2_cost_api+method,args,freeze:true});
    return response.message || {};
}

function qcmc_v2_correction_dialog(frm, row, refresh) {
    const event_id=qcmc_v2_uuid();
    const dialog=new frappe.ui.Dialog({title:row.original===null?__("Record Missed Count"):__("Correct Physical Count"),
        fields:[
            {fieldname:"item",fieldtype:"Data",label:__("Item"),default:row.item,read_only:1},
            {fieldname:"location",fieldtype:"Data",label:__("Location"),default:row.location,read_only:1},
            {fieldname:"original",fieldtype:"Data",label:__("Original Count"),default:row.original??__("Not counted"),read_only:1},
            {fieldname:"approved",fieldtype:"Data",label:__("Current Approved Count"),default:row.approved??__("Not counted"),read_only:1},
            {fieldname:"quantity",fieldtype:"Data",label:__("New Approved Quantity (stock UOM)"),reqd:1},
            {fieldname:"reason",fieldtype:"Small Text",label:__("Reason / Count Evidence"),reqd:1}
        ],
        primary_action_label:__("Record Correction"),
        async primary_action(values) {
            dialog.disable_primary_action();
            try {
                await qcmc_v2_cost_call("record_correction",{reconciliation:frm.doc.name,correction_id:event_id,
                    item:row.item,location:row.location,expected_previous:row.approved??"",
                    approved_quantity:values.quantity,reason:values.reason});
                dialog.hide();
                await refresh();
            } finally { dialog.enable_primary_action(); }
        }
    });
    dialog.show();
}

async function qcmc_v2_cost_review_dialog(frm) {
    const data=await qcmc_v2_cost_call("review",{reconciliation:frm.doc.name});
    const esc=v=>frappe.utils.escape_html(String(v??"—"));
    const main=(data.main_items || []).map(r=>"<tr><td>"+esc(r.item)+"</td><td>"+esc(r.warehouse_qty)+
        "</td><td>"+esc(r.location_shortage)+"</td><td>"+esc(r.location_excess)+"</td><td>"+esc(r.estimated_shortage_value)+
        "</td><td>"+esc(r.estimated_excess_value)+"</td><td>"+esc(r.overallocated)+"</td><td>"+esc(r.unallocated)+
        "</td><td>"+esc(r.negative_locations)+"</td><td>"+esc(r.missing_count)+"</td><td>"+esc(r.target_qty)+
        "</td><td>"+esc(r.warehouse_delta)+"</td></tr>").join("");
    const problems=(data.blockers || []).map(r=>"<li>"+esc(r.item)+" — "+esc(r.code)+"</li>").join("");
    const details=(data.details || []).map((r,index)=>"<tr><td>"+esc(r.item)+"</td><td>"+esc(r.location)+
        "</td><td>"+esc(r.baseline)+"</td><td>"+esc(r.original)+"</td><td>"+esc(r.approved)+"</td><td>"+esc(r.variance)+
        "</td><td>"+esc(r.estimated_value)+"</td><td>"+esc(r.correction?.reason)+"</td><td>"+
        "<button type='button' class='btn btn-default btn-xs qcmc-v2-correct' data-index='"+index+"'>"+
        (r.original===null?__("Record Count"):__("Correct"))+"</button></td></tr>").join("");
    const dialog=new frappe.ui.Dialog({title:__("V2 Cost Accounting Review"),size:"extra-large",
        fields:[{fieldtype:"HTML",fieldname:"review",options:
            "<p>"+__("Diagnostic cutoff only. Posting is not enabled.")+" "+esc(data.cutoff)+"</p>"+
            (problems?"<div class='alert alert-warning'><b>"+__("Unresolved blockers")+"</b><ul>"+problems+"</ul></div>":"")+
            "<h5>"+__("Proposed Main Items — cutoff projection")+"</h5><div class='table-responsive'><table class='table table-bordered'>"+
            "<thead><tr><th>Item</th><th>Warehouse Qty</th><th>Location Shortage</th><th>Location Excess</th><th>Est. Shortage Value</th><th>Est. Excess Value</th><th>Overallocated</th><th>Unallocated</th><th>Negative Locations</th><th>Missing</th><th>Target</th><th>Net Change</th></tr></thead><tbody>"+main+"</tbody></table></div>"+
            "<h5>"+__("Location Count Review")+"</h5><div class='table-responsive' style='max-height:420px;overflow:auto'><table class='table table-bordered'>"+
            "<thead><tr><th>Item</th><th>Location</th><th>Baseline</th><th>Original</th><th>Approved</th><th>Variance</th><th>Est. Value</th><th>Reason</th><th>Action</th></tr></thead><tbody>"+details+"</tbody></table></div>"}]});
    dialog.show();
    dialog.fields_dict.review[String.fromCharCode(36)+"wrapper"].on("click",".qcmc-v2-correct",function() {
        const row=data.details[Number(this.dataset.index)];
        if (!row) return;
        qcmc_v2_correction_dialog(frm,row,async()=>{dialog.hide();await qcmc_v2_cost_review_dialog(frm);});
    });
}

const qcmc_v2_discrepancy_api="qcmc_logic.api.physical_count_discrepancy_v2.";
async function qcmc_v2_discrepancy_call(method,args) {
    const r=await frappe.call({method:qcmc_v2_discrepancy_api+method,args,freeze:true});
    return r.message;
}
async function qcmc_v2_discrepancy_dialog(frm,item) {
    const args={reconciliation:frm.doc.name,item};
    const records=await qcmc_v2_discrepancy_call("status",args);
    const esc=v=>frappe.utils.escape_html(String(v??""));
    const actor=frappe.session.user;
    const details=records.map((r,i)=>{
        const p=r.proposal_data, d=r.decision;
        const rows=p.plan.changes.map(c=>"<tr><td>"+esc(c.location)+"</td><td>"+esc(c.before)+"</td><td>"+esc(c.after)+"</td><td>"+esc(c.reason)+"</td><td>"+esc(c.evidence_reference)+"</td></tr>").join("");
        return "<h5>"+esc(r.proposal)+"</h5><p>"+esc(r.proposed_by)+" | "+esc(r.proposed_at)+" | "+
            esc(d?.decision||"Pending review")+" | "+(p.plan.mathematically_balanced?"Balanced mathematically":"Unresolved imbalance")+"</p>"+
            "<div class='table-responsive'><table class='table table-bordered'><thead><tr><th>Location</th><th>Previous</th><th>Proposed</th><th>Reason</th><th>Evidence</th></tr></thead><tbody>"+rows+"</tbody></table></div>"+
            (d?"<p>Reviewed by "+esc(d.actor)+" | "+esc(d.reason)+"</p>":
                r.proposed_by!==actor?"<button type='button' class='btn btn-default btn-xs pcv2-discrepancy-decide' data-index='"+i+"'>Review decision</button>":"<p>Independent reviewer required.</p>");
    }).join("");
    const dialog=new frappe.ui.Dialog({title:__("V2 Discrepancy Investigation"),size:"extra-large",
        fields:[{fieldtype:"HTML",fieldname:"history",options:
        "<p><strong>"+esc(item)+"</strong> — historical location attribution only. A proposal or approval does not update stock or authorize closing.</p>"+(details||"<p>No proposals recorded.</p>")},
        {fieldtype:"Table",fieldname:"changes",label:__("Proposed book-location corrections"),in_place_edit:true,
            fields:[
                {fieldtype:"Link",options:"Storage Location",fieldname:"location",label:__("Location"),reqd:1,in_list_view:1},
                {fieldtype:"Data",fieldname:"expected_previous",label:__("Previous qty"),reqd:1,in_list_view:1},
                {fieldtype:"Data",fieldname:"proposed_quantity",label:__("Proposed qty"),reqd:1,in_list_view:1},
                {fieldtype:"Data",fieldname:"reason",label:__("Reason"),reqd:1,in_list_view:1},
                {fieldtype:"Data",fieldname:"evidence_reference",label:__("Evidence (Type:Name)"),reqd:1,in_list_view:1}
            ],data:[]}
        ],
        primary_action_label:__("Preview proposal"),
        async primary_action(values){
            const changes=(values.changes||[]).map(({location,expected_previous,proposed_quantity,reason,evidence_reference})=>
                ({location,expected_previous,proposed_quantity,reason,evidence_reference}));
            dialog.disable_primary_action();
            try {
                const p=await qcmc_v2_discrepancy_call("preview",{...args,changes:JSON.stringify(changes)});
                const summary=p.plan.changes.map(c=>esc(c.location)+": "+esc(c.before)+" → "+esc(c.after)).join("<br>");
                const pid=qcmc_v2_uuid();
                const confirm=new frappe.ui.Dialog({title:__("Confirm investigation record"),
                    fields:[{fieldtype:"HTML",fieldname:"summary",options:
                    "<p>"+(p.plan.mathematically_balanced?"Mathematically balanced.":"Unresolved imbalance remains.")+"</p>"+
                    "<p>Document references checked; proposed quantities still require independent verification.</p>"+summary}],
                    primary_action_label:__("Record proposal"),async primary_action(){
                        confirm.disable_primary_action();
                        try {
                            await qcmc_v2_discrepancy_call("record",{...args,proposal_id:pid,
                                changes:JSON.stringify(changes),preview_digest:p.preview_digest});
                            confirm.hide();dialog.hide();await qcmc_v2_discrepancy_dialog(frm,item);
                        } finally {confirm.enable_primary_action();}
                    }});
                confirm.show();
            } finally {dialog.enable_primary_action();}
        }});
    dialog.show();
    dialog.fields_dict.history[String.fromCharCode(36)+"wrapper"].on("click",".pcv2-discrepancy-decide",function(){
        const row=records[Number(this.dataset.index)];
        if(!row)return;
        const decision=new frappe.ui.Dialog({title:__("Independent proposal decision"),
            fields:[{fieldtype:"Select",fieldname:"decision",label:__("Decision"),options:["Rejected","Approved"],reqd:1},
                {fieldtype:"Small Text",fieldname:"reason",label:__("Review findings and evidence justification"),reqd:1}],
            primary_action_label:__("Record decision"),async primary_action(values){
                decision.disable_primary_action();
                try{
                    await qcmc_v2_discrepancy_call("decide",{...args,proposal_id:row.proposal,...values});
                    decision.hide();dialog.hide();await qcmc_v2_discrepancy_dialog(frm,item);
                }finally{decision.enable_primary_action();}
            }});
        decision.show();
    });
}
function qcmc_v2_select_discrepancy(frm) {
    frappe.prompt([{fieldtype:"Link",options:"Item",fieldname:"item",label:__("Reserved item"),reqd:1}],
        values=>qcmc_v2_discrepancy_dialog(frm,values.item),__("Discrepancy Investigation"),__("Open"));
}

async function qcmc_v2_cost_buttons(frm) {
    const response=await frappe.call({method:qcmc_v2_cost_api+"availability",args:{reconciliation:frm.doc.name}});
    if (response.message?.available && frm.doc.docstatus===0 && frm.doc.workflow_state==="For Recon") {
        frm.add_custom_button(__("Cost Accounting Review"),()=>qcmc_v2_cost_review_dialog(frm),__("Physical Count V2"));
        frm.add_custom_button(__("Discrepancy Investigation"),()=>qcmc_v2_select_discrepancy(frm),__("Physical Count V2"));
    }
}

const qcmc_v2_dashboard_api = "qcmc_logic.api.physical_count_dashboard_v2.";

async function qcmc_v2_dashboard_dialog(frm) {
    const response=await frappe.call({method:qcmc_v2_dashboard_api+"dashboard",
        args:{reconciliation:frm.doc.name},freeze:true});
    const data=response.message;
    const p=data.progress, s=data.scanner;
    const esc=v=>frappe.utils.escape_html(String(v??"Not available"));
    const cell=v=>"<td>"+esc(v)+"</td>";
    const table=(headers,rows)=>"<div class='table-responsive'><table class='table table-bordered table-sm'><thead><tr>"+
        headers.map(h=>"<th scope='col'>"+esc(h)+"</th>").join("")+"</tr></thead><tbody>"+
        rows.map(row=>"<tr>"+row.map(cell).join("")+"</tr>").join("")+"</tbody></table></div>";
    const scanner=table(["Device","State","Reported pending","Acknowledged","Last sync"],
        s.sessions.map(r=>[r.device,r.state,r.reported_pending,r.acknowledged_count,r.last_sync]));
    const source=table(["Source","Events"],["Scanner","Manual","Excel"].map(k=>[k,data.event_sources[k]||0]));
    const blockers=s.blockers.map(r=>esc(r.code)+" ("+esc(r.session)+")").join("; ");
    const financial=data.financial_visible&&data.financial?
        "<h5>Provisional item variances ("+esc(data.currency)+")</h5>"+
        table(["Item","Shortage","Excess","Est. shortage value","Est. excess value","Overallocated","Unallocated","Negative locations","Proposed target","Net change"],
        data.financial.main_items.map(r=>[r.item,r.location_shortage,r.location_excess,r.estimated_shortage_value,r.estimated_excess_value,r.overallocated,r.unallocated,r.negative_locations,r.target_qty,r.warehouse_delta]))+
        "<h5>Review blockers</h5>"+table(["Item","Code"],data.financial.blockers.map(r=>[r.item,r.code]))+
        (data.close_audit?"<p>Close audit: "+esc(data.close_audit.name)+" / "+esc(data.close_audit.state)+
            (data.close_audit.native_voucher?" / Native adjustment: "+esc(data.close_audit.native_voucher):"")+"</p>":"")
        :"<p>Financial review is unavailable for this role or workflow state.</p>";
    const pct=p.coverage_percent;
    const header="<p><strong>"+esc(data.reconciliation)+"</strong> | "+esc(data.warehouse)+" | "+esc(data.workflow_state)+"</p>"+
        "<p>"+esc(data.mode)+" | Reservation: "+esc(data.reservation_state)+" | Cutoff: "+esc(data.cutoff)+"</p>"+
        "<p class='text-muted'>"+esc(data.coverage_basis)+". Diagnostic only; no posting authorization.</p>"+
        "<p><strong>"+esc(pct===null?"Coverage unavailable":pct+"%")+"</strong> | Counted: "+esc(p.counted_pairs)+
        " / "+esc(p.expected_pairs)+" | Uncounted: "+esc(p.uncounted_pairs)+" | Additional: "+esc(p.additional_pairs)+"</p>"+
        (pct!==null?"<progress max='100' value='"+esc(pct)+"' aria-label='Captured count coverage' style='width:100%'></progress>":"")+
        "<h5>Count sources</h5>"+source+"<h5>Scanner synchronization</h5>"+
        "<p>Finalized: "+esc(s.finalized)+" / "+esc(s.total)+" | Reported pending: "+esc(s.reported_pending)+
        " (client-reported, not verified offline backlog)</p>"+scanner+
        (blockers?"<p class='text-warning'>"+blockers+"</p>":"")+financial;
    const dialog=new frappe.ui.Dialog({title:__("Physical Count V2 Dashboard"),size:"extra-large",
        fields:[{fieldtype:"HTML",fieldname:"summary",options:header},
            {fieldtype:"Data",fieldname:"item",label:__("Item code (exact match)")},
            {fieldtype:"Data",fieldname:"location",label:__("Storage Location (exact match)")},
            {fieldtype:"Select",fieldname:"status",label:__("Count status"),options:["","Counted","Uncounted","Additional"]},
            {fieldtype:"HTML",fieldname:"details"}],
        primary_action_label:__("Export Excel"),primary_action(){
            const values=dialog.get_values()||{};
            const query=new URLSearchParams({reconciliation:frm.doc.name});
            for(const key of ["item","location","status"]) if(values[key])query.set(key,values[key]);
            window.location.href="/api/method/"+qcmc_v2_dashboard_api+"export_xlsx?"+query.toString();
        }});
    const render=()=>{
        const v=dialog.get_values()||{};
        const pairs=p.scope_pairs.filter(r=>(!v.item||r.item===v.item)&&(!v.location||r.location===v.location)&&
            (!v.status||v.status==="Counted"&&r.counted||v.status==="Uncounted"&&r.captured&&!r.counted||v.status==="Additional"&&!r.captured));
        const keys=new Set(pairs.map(r=>JSON.stringify([r.item,r.location])));
        let html="<h5>Location progress ("+pairs.length+" matching pairs)</h5>"+
            table(["Item","Storage Location","Captured","Counted"],pairs.slice(0,500).map(r=>[r.item,r.location,r.captured?"Yes":"No",r.counted?"Yes":"No"]));
        if(pairs.length>500)html+="<p>First 500 matching rows shown. Export includes all matching rows.</p>";
        if(data.financial_visible&&data.financial){
            const details=data.financial.details.filter(r=>keys.has(JSON.stringify([r.item,r.location])));
            html+="<h5>Location variance detail</h5>"+table(["Item","Location","Baseline","Original","Approved","Variance","Est. value","Reason"],details.slice(0,500).map(r=>[r.item,r.location,r.baseline,r.original,r.approved,r.variance,r.estimated_value,r.correction?.reason]));
        }
        dialog.fields_dict.details[String.fromCharCode(36)+"wrapper"].html(html);
    };
    for(const key of ["item","location","status"])dialog.fields_dict[key].df.onchange=render;
    dialog.show();render();
}

async function qcmc_v2_dashboard_button(frm) {
    const response=await frappe.call({method:qcmc_v2_dashboard_api+"availability",args:{reconciliation:frm.doc.name}});
    if(response.message?.available)frm.add_custom_button(__("Progress Dashboard"),()=>qcmc_v2_dashboard_dialog(frm),__("Physical Count V2"));
}

const qcmc_v2_lifecycle_api="qcmc_logic.api.physical_count_lifecycle_v2.";
async function qcmc_v2_lifecycle_call(method,args) {
    const r=await frappe.call({method:qcmc_v2_lifecycle_api+method,args,freeze:true});
    return r.message;
}
function qcmc_v2_require_saved(frm) {
    if(frm.is_new()||frm.is_dirty()) {
        frappe.msgprint(__("Save this document before using Physical Count V2."));
        return false;
    }
    return true;
}
function qcmc_v2_start_count(frm) {
    if(!qcmc_v2_require_saved(frm))return;
    const d=new frappe.ui.Dialog({title:__("Start Physical Count V2"),size:"large",fields:[
        {fieldtype:"HTML",fieldname:"notice",options:"<p>Starting a count captures the inventory cutoff and reserves the selected scope against conflicting movements. Select the scope carefully; it cannot be changed after starting.</p>"},
        {fieldtype:"Select",fieldname:"mode",label:__("Counting scope"),options:["","Full Warehouse","Partial Count"],reqd:1},
        {fieldtype:"Table",fieldname:"selectors",label:__("Partial scope — select item, optionally location"),in_place_edit:true,
            depends_on:"eval:doc.mode==='Partial Count'",fields:[
                {fieldtype:"Link",options:"Item",fieldname:"item",label:__("Item"),reqd:1,in_list_view:1},
                {fieldtype:"Link",options:"Storage Location",fieldname:"location",label:__("Location"),in_list_view:1,
                    get_query:()=>({filters:{custom_warehouse:frm.doc.set_warehouse,disabled:0,is_group:0}})}
            ],data:[]}
    ],primary_action_label:__("Reserve and Capture"),async primary_action(values){
        if(!qcmc_v2_require_saved(frm))return;
        const selectors=values.mode==="Full Warehouse"?[]:(values.selectors||[]).map(r=>({item:r.item,...(r.location?{location:r.location}:{})}));
        if(values.mode==="Partial Count"&&!selectors.length){frappe.msgprint(__("Select at least one item."));return;}
        d.disable_primary_action();
        try{
            await qcmc_v2_lifecycle_call("start_count",{reconciliation:frm.doc.name,mode:values.mode,selectors:JSON.stringify(selectors)});
            d.hide();await frm.reload_doc();
        }finally{d.enable_primary_action();}
    }});
    d.show();
}
async function qcmc_v2_fifo_rate_approval(frm) {
    if(!qcmc_v2_require_saved(frm))return;
    const p=await qcmc_v2_lifecycle_call("preview_close",{reconciliation:frm.doc.name});
    const checks=p.valuation_checks||{};
    const items=Object.keys(checks).filter(i=>checks[i].rate_basis).sort();
    if(!items.length){frappe.msgprint(__("No eligible FIFO excess valuation is awaiting review."));return;}
    const id=qcmc_v2_uuid();
    const esc=v=>frappe.utils.escape_html(String(v??""));
    const d=new frappe.ui.Dialog({title:__("Approve FIFO Excess Valuation"),fields:[
        {fieldtype:"Select",fieldname:"item",label:__("Item"),options:items,reqd:1},
        {fieldtype:"HTML",fieldname:"evidence"},
        {fieldtype:"Currency",fieldname:"rate",label:__("Approved cost per stock UOM"),reqd:1},
        {fieldtype:"Small Text",fieldname:"reason",label:__("Valuation evidence and justification"),reqd:1}
    ],primary_action_label:__("Record Valuation Approval"),async primary_action(v){
        if(!qcmc_v2_require_saved(frm))return;
        const check=checks[v.item];
        if(!check?.rate_basis||Number(v.rate)<=0)return;
        d.disable_primary_action();
        try {
            await frappe.call({method:"qcmc_logic.physical_count_fifo_rate_approval_v2.record",args:{
                reconciliation:frm.doc.name,item:v.item,approval_id:id,expected_basis:check.rate_basis,rate:v.rate,reason:v.reason},freeze:true});
            d.hide();await qcmc_v2_close_preview(frm);
        }finally{d.enable_primary_action();}
    }});
    const update=()=>{
        const c=checks[d.get_value("item")];
        if(!c)return;
        d.fields_dict.evidence[String.fromCharCode(36)+"wrapper"].html("<p>Excess: "+esc(c.warehouse_delta)+" stock UOM | Approval: "+esc(c.rate_approval?.status)+"</p>"+
            "<p>Native inventory value: "+esc(c.native_queue?.stock_value)+" | Existing quantity: "+esc(c.native_queue?.quantity)+"</p>"+
            "<p>Approval is tied to this exact count and FIFO queue. Closing requires a fresh reviewed preview and enabled posting controls.</p>");
    };
    d.fields_dict.item.df.onchange=update;
    d.show();d.set_value("item",items[0]);update();
}
async function qcmc_v2_close_preview(frm) {
    if(!qcmc_v2_require_saved(frm))return;
    const p=await qcmc_v2_lifecycle_call("preview_close",{reconciliation:frm.doc.name});
    const esc=v=>frappe.utils.escape_html(String(v??""));
    const multi=!!p.multi_voucher_candidate;
    const relevantBlockers=[...(p.blockers||[]).filter(b=>!multi||b.code!=="FIFO_NATIVE_ADJUSTMENT_UNVERIFIED"),...(p.multi_voucher_candidate_blockers||[])];
    const blockers=relevantBlockers.map(b=>"<li>"+esc(b.code)+" "+esc(b.item||"")+" "+esc(b.location||"")+" "+esc(b.reason||"")+"</li>").join("");
    const candidate=p.plan||p.multi_voucher_candidate;
    const rows=(candidate?.main_items||[]).map(r=>"<tr><td>"+esc(r.item_code)+"</td><td>"+esc(r.current_qty)+"</td><td>"+esc(r.target_qty)+"</td><td>"+esc(r.warehouse_delta)+"</td><td>"+esc(r.estimated_value_delta)+"</td></tr>").join("");
    const digest=multi?p.multi_plan_digest:p.plan_digest;
    const ready=!!digest&&(multi?p.multi_posting_enabled:p.posting_enabled)&&!blockers;
    const d=new frappe.ui.Dialog({title:__("Review Close Inventory"),size:"extra-large",fields:[
        {fieldtype:"HTML",fieldname:"preview",options:"<p>"+esc(p.warehouse)+" | "+(ready?"Ready for confirmation":"Posting unavailable or blocked")+"</p>"+
            (blockers?"<ul>"+blockers+"</ul>":"")+
            (multi?"<p><strong>"+(ready?"Multi-voucher adjustment — native document types are selected by valuation method.":"Diagnostic multi-voucher candidate only — operational posting unavailable.")+"</strong></p>":"")+
            (rows?"<div class='table-responsive'><table class='table table-bordered'><thead><tr><th>Item</th><th>Current</th><th>Final</th><th>Adjustment</th><th>Estimated value</th></tr></thead><tbody>"+rows+"</tbody></table></div>":"")+
            "<p>Closing posts verified warehouse adjustments, publishes final locations and releases the reservation. The plan is recalculated before posting.</p>"},
        ...(ready?[{fieldtype:"Check",fieldname:"confirmed",label:__("I have reviewed the adjustments and final quantities"),reqd:1}]:[])
    ],primary_action_label:ready?__("Confirm Close Inventory"):__("Done"),async primary_action(values){
        if(!ready){d.hide();return;}
        if(!values.confirmed||!qcmc_v2_require_saved(frm))return;
        d.disable_primary_action();
        try{
            await qcmc_v2_lifecycle_call(multi?"close_multi_count":"close_count",{reconciliation:frm.doc.name,plan_digest:digest});
            d.hide();await frm.reload_doc();
        }finally{d.enable_primary_action();}
    }});
    d.show();
}
function qcmc_v2_cancel_count(frm) {
    if(!qcmc_v2_require_saved(frm))return;
    const d=new frappe.ui.Dialog({title:__("Controlled Cancellation"),fields:[
        {fieldtype:"HTML",fieldname:"notice",options:"<p>Cancellation reverses the native adjustment and restores the prior location distribution. Subsequent movements, picks and reservations can prevent reversal.</p>"},
        {fieldtype:"Small Text",fieldname:"reason",label:__("Cancellation reason"),reqd:1}
    ],primary_action_label:__("Confirm Cancellation"),async primary_action(values){
        d.disable_primary_action();
        try{
            await qcmc_v2_lifecycle_call("cancel_count",{reconciliation:frm.doc.name,reason:values.reason});
            d.hide();await frm.reload_doc();
        }finally{d.enable_primary_action();}
    }});
    d.show();
}
async function qcmc_v2_operational_buttons(frm) {
    const a=await qcmc_v2_lifecycle_call("availability",{reconciliation:frm.doc.name});
    if(!a?.available)return false;
    const group=__("Physical Count V2");
    if(a.start)frm.add_custom_button(__("Start Physical Count V2"),()=>qcmc_v2_start_count(frm),group);
    if(a.preview){
        frm.add_custom_button(a.close?__("Review & Close Inventory"):__("Preview Close Inventory"),()=>qcmc_v2_close_preview(frm),group);
        frm.add_custom_button(__("Approve FIFO Excess Valuation"),()=>qcmc_v2_fifo_rate_approval(frm),group);
    }
    if(a.cancel)frm.add_custom_button(__("Controlled Cancellation"),()=>qcmc_v2_cancel_count(frm),group);
    if(a.amend)frm.add_custom_button(__("Create Fresh Amendment"),()=>frappe.confirm(
        __("Create a new count with a fresh inventory baseline? Previous counts will not be copied."),
        async()=>{const r=await qcmc_v2_lifecycle_call("amend_count",{reconciliation:frm.doc.name});frappe.set_route("Form","Stock Reconciliation",r.reconciliation);}),group);
    return !!a.active;
}

frappe.ui.form.on("Stock Reconciliation", {
	setup(frm) {
		frm.set_query("location", "custom_physical_count_results", () => ({
			filters: { custom_warehouse: frm.doc.set_warehouse, disabled: 0, is_group: 0 },
		}));
		$(frm.wrapper).on("grid-row-render.qcmc-manual-count", (event, grid_row) => {
			if (grid_row.grid.df.fieldname !== "custom_physical_count_results") return;
			const for_recon = frm.doc.docstatus === 0 && frm.doc.workflow_state === "For Recon";
			const manual_new = for_recon && grid_row.doc.__islocal && !grid_row.doc.submission_id;
			grid_row.toggle_editable("item_code", manual_new);
			grid_row.toggle_editable("location", manual_new);
			grid_row.toggle_editable("physical_count", manual_new);
			grid_row.toggle_editable("warehouse", false);
			grid_row.toggle_editable("cost_acct_cnt", for_recon && !manual_new);
		});
	},

	custom_physical_count(frm) {
		if (cint(frm.doc.custom_physical_count)) {
			frm.set_value("purpose", "Stock Reconciliation");
		}
	},

	async refresh(frm) {
		const physical_count = cint(frm.doc.custom_physical_count);
		const show_calculation_fields = ["For Recon", "Close Inventory"].includes(frm.doc.workflow_state);
		const draft_physical_count = physical_count && frm.doc.docstatus === 0;
		const for_recon = draft_physical_count && frm.doc.workflow_state === "For Recon";
		frm.set_df_property("items", "read_only", physical_count);
		frm.set_df_property("custom_physical_count_results", "read_only", !for_recon);
		if (frm.fields_dict.items && frm.fields_dict.items.grid) {
			frm.fields_dict.items.grid.update_docfield_property("location", "hidden", physical_count);
			frm.fields_dict.items.grid.set_column_disp("quantity_difference", show_calculation_fields);
			frm.fields_dict.items.grid.update_docfield_property("quantity_difference", "hidden", !show_calculation_fields);
		}
		qcmc_configure_physical_count_grid(frm, for_recon, show_calculation_fields);
		frm.refresh_field("items");
		frm.toggle_display("custom_physical_count_results_section", physical_count);
		frm.toggle_display("custom_physical_count_results", !!physical_count);
		frm.toggle_display("custom_physical_count_results_summary", false);
		if (!physical_count) return;
		const v2_active=!frm.is_new()&&await qcmc_v2_operational_buttons(frm);
		if(v2_active)frm.set_df_property("custom_physical_count_results","read_only",true);
		if (!frm.is_new()) await qcmc_v2_dashboard_button(frm);
		if (draft_physical_count && !frm.is_new() && frm.doc.workflow_state === "Draft") {
			await qcmc_v2_manual_buttons(frm);
		}
		if (for_recon && !frm.is_new()) {
			await qcmc_v2_cost_buttons(frm);
		}
		frm.add_custom_button(__("Check Items Location"), () => qcmc_check_items_location(frm), __("Physical Count"));
		if (draft_physical_count && !v2_active && !frm.is_new()) {
			await qcmc_load_reconciliation_review(frm);
			frm.add_custom_button(__("Show Warehouse Stock With No Counts"), () => {
				qcmc_show_reconciliation_review(frm);
			}, __("Physical Count"));
		}
	},
});

frappe.ui.form.on("QCMC Physical Count Result", {
	custom_physical_count_results_add(frm, cdt, cdn) {
		const row = frappe.get_doc(cdt, cdn);
		frappe.model.set_value(cdt, cdn, "warehouse", frm.doc.set_warehouse);
		frappe.model.set_value(cdt, cdn, "device_id", "ERP Manual");
		row.cost_acct_cnt = null;
	},
});
