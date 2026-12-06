frappe.query_reports["Delivery Schedule - Form View"] = {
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
                    out += "<style>@page{size:A4 landscape;margin:8mm 5mm 9mm; @bottom-right {content:\"Page \" counter(page) \" of \" counter(pages);font:6pt Arial;color:#000;}} .c09{width:100%;color:#000;font-family:Arial,Helvetica,sans-serif;line-height:1.22;}" + String.fromCharCode(10) + ".c09 table{border-collapse:collapse;width:100%;table-layout:fixed;}" + String.fromCharCode(10) + ".c09 td,.c09 th,.print-format .c09 td,.print-format .c09 th{padding:1.5px 2px !important;border:0;background:white!important;color:black!important;vertical-align:top!important;white-space:pre-line;word-wrap:break-word;overflow-wrap:break-word;}" + String.fromCharCode(10) + ".c09 thead{display:table-header-group;}" + String.fromCharCode(10) + ".c09 tr{break-inside:avoid;page-break-inside:avoid;}" + String.fromCharCode(10) + ".c09 .num{text-align:right!important;}" + String.fromCharCode(10) + ".c09 .head{position:relative;margin-bottom:7px;}" + String.fromCharCode(10) + ".c09 .stamp{float:right;text-align:left;font-weight:normal;line-height:1.5;}" + String.fromCharCode(10) + ".c09 .title{font-weight:bold;margin:0 0 4px;}" + String.fromCharCode(10) + ".c09 .sub{margin:0;}" + String.fromCharCode(10) + ".c09 .empty{padding:12px!important;text-align:center;}" + String.fromCharCode(10) + ".print-format .c09{margin:0!important;}" + String.fromCharCode(10) + "" + String.fromCharCode(10) + ".c09{font-size:6.5pt;} .c09 .head{font-size:9pt;} .c09 .stamp{font-size:6pt;} .c09 thead th{font-size:8pt;font-weight:bold;text-align:center;border-bottom:1px solid #000!important;vertical-align:bottom!important;}" + String.fromCharCode(10) + ".c09 tbody td{padding-top:2px!important;padding-bottom:2px!important;}" + String.fromCharCode(10) + "</style>" + String.fromCharCode(10) + "";
                    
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
                    
                    out += "" + String.fromCharCode(10) + "<div class=\"c09\">" + String.fromCharCode(10) + "<div class=\"head\"><div class=\"stamp\">";
                    out += String( esc(stamp) );
                    out += "<br>";
                    out += String( esc(clock) );
                    out += "</div><p class=\"title\">";
                    out += String( esc(company) );
                    out += "</p><p class=\"title\">Delivery Schedule - Form View</p><p class=\"sub\">As of : ";
                    out += String( esc(date(filters.delivery_date)) );
                    out += "</p></div>" + String.fromCharCode(10) + "<table><colgroup><col style=\"width:5%\"><col style=\"width:7.5%\"><col style=\"width:5%\"><col style=\"width:5%\"><col style=\"width:10%\"><col style=\"width:20.5%\"><col style=\"width:5.5%\"><col style=\"width:13.5%\"><col style=\"width:3.5%\"><col style=\"width:5%\"><col style=\"width:5%\"><col style=\"width:8.5%\"><col style=\"width:6%\"></colgroup>" + String.fromCharCode(10) + "<thead><tr><th>AREA</th><th>SO No</th><th>Date</th><th>Cust Code</th><th>Customer Name</th><th>Delivery Address</th><th>Product</th><th>Description</th><th>UOM</th><th>Order qty</th><th>Served</th><th>Remarks</th><th>DR NO</th></tr></thead>" + String.fromCharCode(10) + "<tbody>" + String.fromCharCode(10) + "";
                     for(var i=0;i<rows.length;i++){var r=rows[i]; 
                    out += "" + String.fromCharCode(10) + "<tr><td>";
                    out += String( esc(area(r)) );
                    out += "</td><td>";
                    out += String( esc(r.sales_order) );
                    out += "</td><td>";
                    out += String( esc(date(r.so_date)) );
                    out += "</td><td>";
                    out += String( esc(r.customer) );
                    out += "</td><td>";
                    out += String( esc(r.customer_name) );
                    out += "</td><td>";
                    out += String( esc(r.delivery_address) );
                    out += "</td><td>";
                    out += String( esc(r.item_code) );
                    out += "</td><td>";
                    out += String( esc(r.item_name) );
                    out += "</td><td>";
                    out += String( esc(r.uom) );
                    out += "</td><td class=\"num\">";
                    out += String( esc(qty(r.order_qty,2)) );
                    out += "</td><td class=\"num\">";
                    out += String( esc(qty(r.served_qty,2)) );
                    out += "</td><td>";
                    out += String( esc([r.remarks,r.special_instructions].filter(Boolean).join(String.fromCharCode(10))) );
                    out += "</td><td>";
                    out += String( esc(r.dr_numbers) );
                    out += "</td></tr>" + String.fromCharCode(10) + "";
                     } 
                    out += "" + String.fromCharCode(10) + "";
                     if(!rows.length){ 
                    out += "<tr><td class=\"empty\" colspan=\"13\">No schedules for the selected filters.</td></tr>";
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
                    '<style>*{box-sizing:border-box}body{margin:0;background:#ccd3d6;font-family:Arial,sans-serif}.preview-tools{position:sticky;top:0;z-index:2;background:#fff;padding:10px 16px;border-bottom:1px solid #aaa;text-align:right}.preview-tools button{margin-left:8px;padding:7px 14px;cursor:pointer}.preview-paper{width:297mm;min-height:210mm;margin:18px auto;padding:10mm 5mm;background:#fff;box-shadow:0 1px 6px #aaa}.preview-paper table{max-width:100%}@media print{body{background:#fff}.preview-tools{display:none!important}.preview-paper{width:auto;min-height:0;margin:0;padding:0;box-shadow:none}html,body{width:auto;height:auto}}</style></head><body>' +
                    '<div class="preview-tools">A4 Landscape <button id="c09-print">Print / Save PDF</button><button id="c09-close">Close</button></div><main class="preview-paper">' + html + '</main></body></html>');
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