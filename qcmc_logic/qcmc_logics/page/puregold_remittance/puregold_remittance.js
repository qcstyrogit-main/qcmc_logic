frappe.pages["puregold-remittance"].on_page_load = function(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("Puregold Remittance"), single_column: true});
    const company = page.add_field({fieldname:"company", label:__("Company"), fieldtype:"Link", options:"Company", default:frappe.defaults.get_user_default("Company"), reqd:1});
    const posting = page.add_field({fieldname:"posting_date", label:__("Posting Date"), fieldtype:"Date", default:frappe.datetime.get_today(), reqd:1});
    const body = jQuery('<div class="frappe-card p-4"><h4>Upload payment advice</h4><p class="text-muted">Puregold / Ayagold HTML. Saves a batch for review only.</p><label for="puregold-file">HTML file</label><input id="puregold-file" type="file" accept=".html,.htm" class="form-control"><div class="mt-3 remittance-result" role="status"></div></div>').appendTo(page.main);
    const input = body.find("input")[0];
    const result = body.find(".remittance-result");
    let busy = false;
    page.add_inner_button(__("Saved Batches"), () => frappe.set_route("List", "Remittance Import"));
    page.set_primary_action(__("Upload and Parse"), async () => {
        if (busy) return;
        const file = input.files[0];
        if (!file || !company.get_value() || !posting.get_value()) {
            frappe.msgprint(__("Select a company, posting date and HTML file."));
            return;
        }
        if (file.size > 5000000) { frappe.msgprint(__("Maximum file size is 5 MB.")); return; }
        busy = true;
        result.text(__("Importing..."));
        try {
            const bytes = new Uint8Array(await file.arrayBuffer());
            let binary = "";
            for (let i=0; i<bytes.length; i+=8192) binary += String.fromCharCode(...bytes.subarray(i,i+8192));
            const response = await frappe.call({method:"qcmc_logic.qcmc_logics.page.puregold_remittance.puregold_remittance.import_html",
                args:{company:company.get_value(), posting_date:posting.get_value(), filename:file.name, content:btoa(binary)}, freeze:true});
            const d = response.message;
            result.empty().append(jQuery("<p>").text(__("Saved batch") + ": " + d.name + " | " + d.line_count + " lines | PHP " + d.net_amount));
            jQuery("<button class=btn>").text(__("Open batch")).on("click", () => frappe.set_route("Form","Remittance Import",d.name)).appendTo(result);
            input.value = "";
        } catch (error) { result.text(__("Import failed. Review the error message and retry.")); }
        finally { busy = false; }
    });
};