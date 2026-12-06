frappe.query_reports["Delivery Schedule - Grouped View"] = {
    onload(report) {
        report.page.add_inner_button(__("Print Preview"), () => {
            const filters = report.get_filter_values();
            if (!filters.company || !filters.delivery_date) {
                frappe.msgprint(__("Select a Company and Delivery Date first."));
                return;
            }
            if (!Array.isArray(report.data) || !report.data.length) {
                frappe.msgprint(__("No schedules to print. Refresh the report after selecting filters."));
                return;
            }
            const preview = window.open("", "_blank");
            if (!preview) {
                frappe.msgprint(__("Allow pop-ups for this site to open the print preview."));
                return;
            }
            const data = report.data.filter(row => row && row.sales_order && row.item_code).map(row => ({...row}));
            if (!data.length) {
                preview.close();
                frappe.msgprint(__("No schedules to print."));
                return;
            }
            preview.document.title = "Delivery Schedule Print Preview";
            preview.document.body.textContent = "Preparing print preview...";
            try {
                // Compiled from the adjacent report HTML; no RPC or server reload needed.
                const render = function(data, filters) {
                    let out = '';
                    out += "<style>@page{size:A4 portrait;margin:10mm 5mm 9mm; @top-right {content:\"Page \" counter(page) \" of \" counter(pages);font:8pt Arial;color:#000;}} .c09{width:100%;color:#000;font-family:Arial,Helvetica,sans-serif;line-height:1.22;}" + String.fromCharCode(10) + ".c09 table{border-collapse:collapse;width:100%;table-layout:fixed;}" + String.fromCharCode(10) + ".c09 td,.c09 th,.print-format .c09 td,.print-format .c09 th{padding:1.5px 2px !important;border:0;background:white!important;color:black!important;vertical-align:top!important;white-space:pre-line;word-wrap:break-word;overflow-wrap:break-word;}" + String.fromCharCode(10) + ".c09 thead{display:table-header-group;}" + String.fromCharCode(10) + ".c09 tr{break-inside:avoid;page-break-inside:avoid;}" + String.fromCharCode(10) + ".c09 .num{text-align:right!important;}" + String.fromCharCode(10) + ".c09 .head{position:relative;margin-bottom:7px;}" + String.fromCharCode(10) + ".c09 .stamp{float:right;text-align:left;font-weight:normal;line-height:1.5;}" + String.fromCharCode(10) + ".c09 .title{font-weight:bold;margin:0 0 4px;}" + String.fromCharCode(10) + ".c09 .sub{margin:0;}" + String.fromCharCode(10) + ".c09 .empty{padding:12px!important;text-align:center;}" + String.fromCharCode(10) + ".print-format .c09{margin:0!important;}" + String.fromCharCode(10) + "" + String.fromCharCode(10) + ".c09{font-size:8pt;} .c09 .head{font-size:10pt;margin-bottom:20px;} .c09 .stamp{font-size:9pt;}" + String.fromCharCode(10) + ".c09 thead th{font-size:8pt;font-weight:normal;text-align:center;border:1px solid #000!important;vertical-align:middle!important;}" + String.fromCharCode(10) + ".c09 .area td{padding-top:12px!important;padding-bottom:4px!important;font-weight:bold;}" + String.fromCharCode(10) + ".c09 .area span{display:inline-block;width:46%;border-bottom:3px double #000;}" + String.fromCharCode(10) + ".c09 .customer td{font-size:9pt;font-weight:bold;padding-top:7px!important;padding-bottom:4px!important;}" + String.fromCharCode(10) + ".c09 .address td{font-size:9pt;padding-top:3px!important;padding-bottom:3px!important;}" + String.fromCharCode(10) + ".c09 .customer,.c09 .area,.c09 .address{page-break-after:avoid;break-after:avoid;}" + String.fromCharCode(10) + ".c09 .handover td{padding-top:4px!important;padding-bottom:4px!important;border-bottom:1px solid #000!important;}" + String.fromCharCode(10) + ".c09 .dr-label{font-weight:bold;color:#e00000;white-space:pre-line;}" + String.fromCharCode(10) + ".c09 .line{display:block;width:95%;height:10px;border-bottom:1px solid #000;}" + String.fromCharCode(10) + "</style>" + String.fromCharCode(10) + "";
                    
                    var esc=function(v){return v===null||v===undefined?"":String(v).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");};
                    var raw=function(v){return v===null||v===undefined?"":String(v);};
                    var qty=function(v,dec){return v===null||v===undefined||v===""?"":Number(v).toLocaleString("en-US",{minimumFractionDigits:dec,maximumFractionDigits:Math.max(dec,3)});};
                    var date=function(v){var p=raw(v).split("T")[0].split("-");return p.length===3?Number(p[1])+"/"+Number(p[2])+"/"+p[0].slice(-2):raw(v);};
                    var fullDate=function(v){var p=raw(v).split("-");if(p.length!==3)return raw(v);return new Date(Number(p[0]),Number(p[1])-1,Number(p[2])).toLocaleDateString("en-US",{weekday:"long",year:"numeric",month:"long",day:"numeric"});};
                    var now=new Date();
                    var stamp=now.toLocaleDateString("en-US");
                    var clock=now.toLocaleTimeString("en-US");
                    var rows=(data||[]).filter(function(r){return r&&r.sales_order&&r.item_code;}).slice();
                    var area=function(r){return r.coordinator_name||r.coordinator;};
                    var cmp=function(a,b){return raw(a).localeCompare(raw(b));};
                    rows.sort(function(a,b){return cmp(area(a),area(b))||cmp(a.customer,b.customer)||cmp(a.sales_order,b.sales_order)||cmp(a.item_code,b.item_code);});
                    var company=filters.company==="QC Styropackaging Corporation"?"Q.C. Styropackaging Corporation":filters.company;
                    
                    out += "" + String.fromCharCode(10) + "<div class=\"c09\"><div class=\"head\"><div class=\"stamp\">";
                    out += String( esc(stamp) );
                    out += "<br>";
                    out += String( esc(clock) );
                    out += "</div><p class=\"title\">";
                    out += String( esc(filters.company==="QC Styropackaging Corporation"?"QCStyropackaging Corp.":filters.company) );
                    out += "</p><p class=\"title\">DELIVERY SCHEDULE</p><p class=\"title\">As of : ";
                    out += String( esc(fullDate(filters.delivery_date)) );
                    out += "</p></div>" + String.fromCharCode(10) + "<table><colgroup><col style=\"width:10%\"><col style=\"width:7%\"><col style=\"width:12%\"><col style=\"width:31%\"><col style=\"width:5%\"><col style=\"width:9%\"><col style=\"width:9%\"><col style=\"width:8.5%\"><col style=\"width:8.5%\"></colgroup>" + String.fromCharCode(10) + "<thead><tr><th>SO No</th><th>SO Date</th><th>Product Code</th><th>Product Description</th><th>UOM</th><th>Committed<br>QTY</th><th>DR/SI given<br>to Logistics</th><th>DR/SI back<br>to Sales</th><th>DR/SI given<br>to C&amp;C</th></tr></thead>" + String.fromCharCode(10) + "<tbody>" + String.fromCharCode(10) + "";
                     for(var i=0;i<rows.length;i++){var r=rows[i];var p=i?rows[i-1]:null;var n=i+1<rows.length?rows[i+1]:null;
                    var newArea=!p||area(p)!==area(r);
                    var newCustomer=newArea||p.customer!==r.customer;
                    var newOrder=newCustomer||p.sales_order!==r.sales_order;
                    var last=!n||area(n)!==area(r)||n.customer!==r.customer||n.sales_order!==r.sales_order;
                    if(newArea){ 
                    out += "" + String.fromCharCode(10) + "<tr class=\"area\"><td colspan=\"9\"><span>";
                    out += String( esc(area(r)) );
                    out += "</span></td></tr>" + String.fromCharCode(10) + "";
                     } if(newCustomer){ 
                    out += "" + String.fromCharCode(10) + "<tr class=\"customer\"><td>";
                    out += String( esc(r.customer) );
                    out += "</td><td colspan=\"8\">";
                    out += String( esc(r.customer_name) );
                    out += "</td></tr>" + String.fromCharCode(10) + "";
                     } if(newOrder){ 
                    out += "" + String.fromCharCode(10) + "<tr class=\"address\"><td colspan=\"9\">Deliver to: <b>";
                    out += String( esc(r.delivery_address) );
                    out += "</b>";
                     if(r.special_instructions){ 
                    out += "<br>Special Instructions: <b>";
                    out += String( esc(r.special_instructions) );
                    out += "</b>";
                     } 
                    out += "</td></tr>" + String.fromCharCode(10) + "";
                     } 
                    out += "" + String.fromCharCode(10) + "<tr><td>";
                    out += String( esc(r.sales_order) );
                    out += "</td><td>";
                    out += String( esc(date(r.so_date)) );
                    out += "</td><td>";
                    out += String( esc(r.item_code) );
                    out += "</td><td>";
                    out += String( esc(r.item_name) );
                    out += "</td><td>";
                    out += String( esc(r.uom) );
                    out += "</td><td class=\"num\">";
                    out += String( esc(qty(r.committed_qty,0)) );
                    out += "</td><td></td><td></td><td></td></tr>" + String.fromCharCode(10) + "";
                     if(r.remarks){ 
                    out += "<tr><td></td><td colspan=\"5\">Remarks: ";
                    out += String( esc(r.remarks) );
                    out += "</td><td></td><td></td><td></td></tr>";
                     } 
                    out += "" + String.fromCharCode(10) + "";
                     if(last){ var dr=[],si=[];for(var j=i;j>=0&&rows[j].sales_order===r.sales_order&&rows[j].customer===r.customer&&area(rows[j])===area(r);j--){[["dr_numbers",dr],["si_numbers",si]].forEach(function(pair){raw(rows[j][pair[0]]).split(",").forEach(function(v){v=v.trim();if(v&&pair[1].indexOf(v)===-1)pair[1].push(v);});});} 
                    out += "" + String.fromCharCode(10) + "<tr class=\"handover\"><td colspan=\"6\" style=\"text-align:right\"><span class=\"dr-label\">DR No/SI No : &nbsp; ";
                    out += String( esc(dr.join(", ")||"_") );
                    out += " / ";
                    out += String( esc(si.join(", ")||"_") );
                    out += "</span></td><td><span class=\"line\"></span></td><td><span class=\"line\"></span></td><td><span class=\"line\"></span></td></tr>" + String.fromCharCode(10) + "";
                     } } 
                    out += "" + String.fromCharCode(10) + "";
                     if(!rows.length){ 
                    out += "<tr><td class=\"empty\" colspan=\"9\">No schedules for the selected filters.</td></tr>";
                     } 
                    out += "" + String.fromCharCode(10) + "</tbody></table></div>";
                    return out;
                };
                const html = render(data, filters);
                if (!html.includes('class="c09"') || !html.includes("<table>")) {
                    throw new Error("Custom print template did not render");
                }
                const doc = preview.document;
                doc.open();
                doc.write('<!doctype html><html><head><meta charset="utf-8"><title>Delivery Schedule - Print Preview</title>' +
                    '<style>*{box-sizing:border-box}body{margin:0;background:#ccd3d6;font-family:Arial,sans-serif}.preview-tools{position:sticky;top:0;z-index:2;background:#fff;padding:10px 16px;border-bottom:1px solid #aaa;text-align:right}.preview-tools button{margin-left:8px;padding:7px 14px;cursor:pointer}.preview-paper{width:210mm;min-height:297mm;margin:18px auto;padding:10mm 5mm;background:#fff;box-shadow:0 1px 6px #aaa}.preview-paper table{max-width:100%}@media print{body{background:#fff}.preview-tools{display:none!important}.preview-paper{width:auto;min-height:0;margin:0;padding:0;box-shadow:none}html,body{width:auto;height:auto}}</style></head><body>' +
                    '<div class="preview-tools">A4 Portrait <button id="c09-print">Print / Save PDF</button><button id="c09-close">Close</button></div><main class="preview-paper">' + html + '</main></body></html>');
                doc.close();
                doc.getElementById("c09-print").addEventListener("click", () => preview.print());
                doc.getElementById("c09-close").addEventListener("click", () => preview.close());
            } catch (error) {
                if (!preview.closed) preview.document.body.textContent = "Unable to render custom print preview: " + error.message;
                frappe.msgprint(__("Unable to render the custom delivery schedule print format."));
            }
        });
    },
    filters: [
        {fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1, default: frappe.defaults.get_user_default("Company")},
        {fieldname: "delivery_date", label: __("Delivery Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today()},
        {fieldname: "coordinator", label: __("Coordinator (SO Owner)"), fieldtype: "Link", options: "User"}
    ]
};