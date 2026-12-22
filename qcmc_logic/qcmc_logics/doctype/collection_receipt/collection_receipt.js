frappe.ui.form.on("Collection Receipt", {
    setup(frm) {
        frm.set_query("sales_taxes_and_charges_template", "instruments", () => ({
            filters: {company: frm.doc.company, disabled: 0}
        }));
        frm.set_query("paid_to", "instruments", () => ({
            filters: {company: frm.doc.company, is_group: 0, account_type: ["in", ["Cash", "Bank"]]}
        }));
        frm.set_query("bank_account", "instruments", (doc, cdt, cdn) => {
            const row = locals[cdt][cdn];
            const filters = {company: frm.doc.company, is_company_account: 1, disabled: 0};
            if (row.bank) filters.bank = row.bank;
            return {filters};
        });
        frm.set_query("account", "deductions", () => ({
            filters: {company: frm.doc.company, is_group: 0}
        }));
        frm.set_query("account_head", "taxes", () => ({
            filters: {company: frm.doc.company, is_group: 0}
        }));
        frm.set_query("reference_doctype", "references", () => ({
            filters: {name: "Sales Invoice"}
        }));
        frm.set_query("reference_name", "references", () => receipt_invoice_query(frm));

    },
    customer(frm) { return receipt_load_invoice_options(frm); },
    posting_date(frm) { return receipt_load_invoice_options(frm); },
    async company(frm) {
        if (frm.doc.docstatus !== 0) return;
        await receipt_load_invoice_options(frm);
        for (const row of frm.doc.instruments || []) {
            await frappe.model.set_value(row.doctype, row.name, "bank_account", "");
            await frappe.model.set_value(row.doctype, row.name, "bank", "");
            await receipt_set_payment_account(frm, row, true);
        }
    },
    refresh(frm) {
        if (frm.is_new() && frm.doc.amended_from && frm.doc.docstatus === 0) {
            for (const row of frm.doc.instruments || []) {
                if (row.payment_entry) {
                    row.payment_entry = null;
                    frm.dirty();
                }
            }
            frm.refresh_field("instruments");
        }
        receipt_instrument_options(frm);
        receipt_underpayment_display(frm);
        receipt_update_total_received(frm);
        receipt_render_unapplied(frm);
        if (frm.doc.docstatus === 0) {
            receipt_load_invoice_options(frm);
            for (const row of frm.doc.instruments || []) {
                if (!row.paid_to && row.mode_of_payment && frm.doc.company) {
                    receipt_set_payment_account(frm, row).catch(() => {});
                }
            }
            frm.add_custom_button(__("Auto Allocate Invoices"), async () => {
                const snapshot = JSON.stringify(frm.doc);
                const response = await frm.call("suggest_allocations");
                if (snapshot !== JSON.stringify(frm.doc)) {
                    frappe.msgprint(__("Receipt changed during calculation. Please retry."));
                    return;
                }
                const rows = response.message || [];
                if (!rows.length) {
                    frappe.msgprint(__("No remaining allocation available."));
                    return;
                }
                frappe.confirm(__("Apply {0} suggested allocations to oldest outstanding invoices?", [rows.length]), () => {
                    if (snapshot !== JSON.stringify(frm.doc)) {
                        frappe.msgprint(__("Receipt changed. Please calculate again."));
                        return;
                    }
                    for (const row of rows) {
                        const existing = (frm.doc.references || []).find(r =>
                            r.instrument_key === row.instrument_key && r.reference_doctype === row.reference_doctype &&
                            r.reference_name === row.reference_name);
                        if (existing) {
                            existing.allocated_amount = flt(existing.allocated_amount + row.additional_allocation, 2);
                        } else {
                            frm.add_child("references", {
                                instrument_key: row.instrument_key, reference_doctype: row.reference_doctype,
                                reference_name: row.reference_name, invoice_number: row.invoice_number, document_date: row.document_date,
                                outstanding_amount: row.outstanding_amount, allocated_amount: row.additional_allocation
                            });
                        }
                    }
                    frm.refresh_field("references");
                    frm.dirty();
                    receipt_refresh_reference_balances(frm);
                });
            });
            frm.add_custom_button(__("Preview Payment Entries"), async () => {
                const missing = (frm.doc.deductions || []).find(row => !row.cost_center);
                if (missing) {
                    frappe.msgprint(__("Deduction row {0}: Cost Center is required.", [missing.idx]));
                    return;
                }
                const snapshot = JSON.stringify(frm.doc);
                const response = await frm.call("preview_payment_entries");
                if (snapshot !== JSON.stringify(frm.doc)) {
                    frappe.msgprint(__("Receipt changed during calculation. Please retry."));
                    return;
                }
                const results = response.message || [];
                const escape = value => frappe.utils.escape_html(String(value ?? ""));
                const rows = results.map(result => {
                    const instrument = (frm.doc.instruments || []).find(r => r.instrument_key === result.instrument_key);
                    if (instrument) {
                        instrument.applied_amount = result.allocated;
                        instrument.unallocated_amount = result.unallocated;
                    }
                    const label = [instrument?.mode_of_payment, instrument?.reference_no].filter(Boolean).join(" / ") || result.instrument_key;
                    return "<tr><td>" + escape(label) + "</td><td class='text-right'>" + escape(format_currency(result.allocated)) +
                        "</td><td class='text-right'>" + escape(format_currency(result.unallocated)) +
                        "</td><td class='text-right'>" + escape(format_currency(result.difference)) +
                        "</td><td>" + escape((result.underpayment_review || []).join(", ")) + "</td></tr>";
                }).join("");
                frm.refresh_field("instruments");
                receipt_render_unapplied(frm, results);
                frm.dirty();
                frappe.msgprint({
                    title: __("Payment Entry Preview — no records posted"),
                    message: "<div class='table-responsive'><table class='table table-bordered'><thead><tr><th>" +
                        __("Instrument") + "</th><th>" + __("Allocated") + "</th><th>" + __("Unallocated") +
                        "</th><th>" + __("Difference") + "</th><th>" + __("Underpayment Review") +
                        "</th></tr></thead><tbody>" + rows + "</tbody></table></div>",
                    indicator: results.some(r => Math.abs(flt(r.difference,2)) > 0 || (r.underpayment_review || []).length) ? "orange" : "blue"
                });
            });
            frm.add_custom_button(__("Calculate Taxes"), async () => {
                const snapshot = JSON.stringify(frm.doc);
                const response = await frm.call("preview_taxes");
                if (snapshot !== JSON.stringify(frm.doc)) {
                    frappe.msgprint(__("Receipt changed during calculation. Please retry."));
                    return;
                }
                let total = 0;
                for (const result of response.message || []) {
                    const rows = (frm.doc.taxes || []).filter(r => r.instrument_key === result.instrument_key);
                    rows.forEach((row, i) => {
                        row.tax_amount = result.taxes[i].tax_amount;
                        row.row_id = result.taxes[i].row_id;
                    });
                    total += flt(result.total_taxes);
                }
                frm.set_value("total_taxes", flt(total, 2));
                frm.refresh_field("taxes");
                frm.dirty();
            });
            frm.add_custom_button(__("Get Outstanding Invoices"), async () => {
                if (!(frm.doc.instruments || []).length || !frm.doc.company || !frm.doc.customer) {
                    frappe.msgprint(__("Select company, customer and add a payment instrument first."));
                    return;
                }
                const company = frm.doc.company, customer = frm.doc.customer;
                const response = await frm.call("outstanding_invoices");
                if (company !== frm.doc.company || customer !== frm.doc.customer) return;
                const rows = response.message || [];
                const instruments = (frm.doc.instruments || []).filter(r => r.instrument_key);
                if (!rows.length || !instruments.length) {
                    frappe.msgprint(__("No eligible outstanding invoices or payment instruments found."));
                    return;
                }
                const dialog = new frappe.ui.Dialog({
                    title: __("Allocate Outstanding Invoice"),
                    fields: [
                        {fieldname:"instrument", label:__("Payment Instrument"), fieldtype:"Select", options:instruments.map(r => ({value:r.instrument_key, label:receipt_instrument_label(r)})), reqd:1},
                        {fieldname:"invoice", label:__("Invoice Number"), fieldtype:"Autocomplete", options:[...new Set(rows.filter(r => receipt_available_balance(frm, r) > 0).map(r => r.invoice_number))], reqd:1},
                        {fieldname:"amount", label:__("Invoice Allocation"), fieldtype:"Currency", reqd:1}
                    ],
                    primary_action_label: __("Add Reference"),
                    primary_action(values) {
                        if (company !== frm.doc.company || customer !== frm.doc.customer ||
                            !(frm.doc.instruments || []).some(r => r.instrument_key === values.instrument)) return;
                        const matches = rows.filter(r => r.invoice_number === values.invoice);
                        if (matches.length !== 1) {
                            frappe.msgprint(__("Select a unique outstanding invoice number."));
                            return;
                        }
                        const invoice = matches[0];
                        const existing = (frm.doc.references || []).filter(r => r.reference_doctype === "Sales Invoice" && r.reference_name === invoice.reference_name);
                        const remaining = flt(invoice.outstanding_amount - existing.reduce((sum,r) => sum + flt(r.allocated_amount),0),2);
                        if (flt(values.amount,2) <= 0 || flt(values.amount,2) > remaining) {
                            frappe.msgprint(__("Allocation must be positive and cannot exceed the remaining invoice balance."));
                            return;
                        }
                        frm.add_child("references", {instrument_key:values.instrument, reference_doctype:"Sales Invoice", reference_name:invoice.reference_name, invoice_number:invoice.invoice_number, document_date:invoice.document_date, outstanding_amount:remaining, allocated_amount:values.amount});
                        frm.refresh_field("references");
                        frm.dirty();
                        dialog.hide();
                        receipt_refresh_reference_balances(frm);
                    }
                });
                dialog.show();
            });
        }
    }
});
function receipt_update_total_received(frm) {
    const total = (frm.doc.instruments || []).reduce(
        (sum, row) => sum + flt(row.paid_amount, 2), 0
    );
    frm.set_value("total_received", flt(total, 2));
}
function receipt_render_unapplied(frm, preview) {
    const wrapper = frm.get_field("total_taxes")?.wrapper;
    if (!wrapper) return;
    wrapper.querySelector(".receipt-unapplied-summary")?.remove();
    const panel = document.createElement("div");
    panel.className = "receipt-unapplied-summary mt-3";
    const label = document.createElement("div");
    label.className = "control-label";
    label.textContent = __("Total Unapplied Amount");
    panel.appendChild(label);
    const value = document.createElement("div");
    value.className = "like-disabled-input";
    const instruments = frm.doc.instruments || [];
    const simple = !(frm.doc.deductions || []).length && !(frm.doc.taxes || []).length;
    const sum = preview ? preview.reduce((n, r) => n + flt(r.unallocated), 0)
        : frm.doc.docstatus !== 0 ? instruments.reduce((n, r) => n + flt(r.unallocated_amount), 0)
        : simple ? instruments.reduce((n, r) => n + Math.max(0, flt(r.paid_amount, 2) -
            (frm.doc.references || []).filter(ref => ref.instrument_key === r.instrument_key)
                .reduce((a, ref) => a + flt(ref.allocated_amount, 2), 0)), 0) : null;
    value.textContent = sum == null ? __("Preview Payment Entries to calculate") : format_currency(flt(sum, 2));
    panel.appendChild(value);
    wrapper.appendChild(panel);
}
async function receipt_set_payment_account(frm, row, replace_existing = false) {
    if (frm.doc.docstatus !== 0) return;
    const company = frm.doc.company;
    const mode = row.mode_of_payment;
    if (!replace_existing && row.paid_to) return;
    if (replace_existing && row.paid_to) {
        await frappe.model.set_value(row.doctype, row.name, "paid_to", "");
    }
    if (!company || !mode) return;
    // Bank instruments may use the explicitly selected Company Bank Account
    // even when that Mode of Payment has no generic default account.
    const modeDoc = await frappe.db.get_doc("Mode of Payment", mode);
    if (frm.doc.docstatus !== 0 || frm.doc.company !== company ||
        row.mode_of_payment !== mode || !(frm.doc.instruments || []).includes(row) ||
        row.bank_account || row.paid_to) return;
    if (modeDoc.type === "Bank" && !(modeDoc.accounts || []).some(
        entry => entry.company === company && entry.default_account)) return;
    const response = await frappe.xcall(
        "erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account",
        {mode_of_payment: mode, company: company}
    );
    if (frm.doc.docstatus === 0 && frm.doc.company === company &&
        row.mode_of_payment === mode && (frm.doc.instruments || []).includes(row) &&
        !row.paid_to) {
        await frappe.model.set_value(row.doctype, row.name, "paid_to", response.account);
    }
}
function receipt_instrument_label(row) {
    return [String(row.idx || ""), row.mode_of_payment || __("Payment"),
        row.reference_no, format_currency(flt(row.paid_amount))].filter(Boolean).join(" / ");
}
function receipt_available_balance(frm, invoice, except_row) {
    return flt(flt(invoice.outstanding_amount, 2) - (frm.doc.references || [])
        .filter(r => r !== except_row && r.reference_name === invoice.reference_name)
        .reduce((sum, r) => sum + flt(r.allocated_amount, 2), 0), 2);
}
function receipt_render_invoice_taxes(frm, rows) {
    const wrapper = frm.get_field("taxes").grid.wrapper.get(0);
    if (!wrapper) return;
    wrapper.querySelector(".receipt-invoice-tax-summary")?.remove();
    if (frm.doc.docstatus !== 0) return;
    const selected = new Set((frm.doc.references || []).map(row => row.reference_name).filter(Boolean));
    const invoices = (rows || []).filter(row => selected.has(row.reference_name) && Array.isArray(row.invoice_taxes));
    if (!invoices.length) return;
    function append(parent, tag, content, className) {
        const el = document.createElement(tag);
        if (content != null) el.textContent = content;
        if (className) el.className = className;
        parent.appendChild(el);
        return el;
    }
    const panel = append(wrapper, "div", null, "receipt-invoice-tax-summary border rounded p-3 mb-3");
    wrapper.prepend(panel);
    append(panel, "div", __("Taxes recognized on selected Sales Invoices"), "font-weight-bold mb-2");
    append(panel, "div", __("Read-only invoice taxes. CWT already recognized here must not be entered again in Payment Entry Taxes and Charges."), "text-muted small mb-2");
    const table = append(panel, "table", null, "table table-sm table-bordered mb-0");
    const header = append(append(table, "thead"), "tr");
    for (const label of [__("Invoice Number"), __("Invoice Tax"), __("Recognized Amount")]) {
        append(header, "th", label);
    }
    const body = append(table, "tbody");
    for (const invoice of invoices) {
        const taxes = invoice.invoice_taxes.length ? invoice.invoice_taxes : [{description: __("No invoice taxes"), amount: 0}];
        for (const tax of taxes) {
            const tr = append(body, "tr");
            append(tr, "td", invoice.invoice_number);
            append(tr, "td", tax.account_head || tax.description || "");
            append(tr, "td", format_currency(tax.amount, invoice.currency), "text-right");
        }
    }
    const totals = new Map();
    for (const invoice of invoices) {
        for (const tax of invoice.invoice_taxes) {
            const key = tax.account_head || tax.description || "";
            totals.set(key, flt((totals.get(key) || 0) + flt(tax.amount, 2), 2));
        }
    }
    append(panel, "div", __("Consolidated Invoice Taxes"), "font-weight-bold mt-3 mb-2");
    const consolidated = append(panel, "table", null, "table table-sm table-bordered mb-2");
    for (const [account, amount] of totals) {
        const tr = append(consolidated, "tr");
        append(tr, "td", account);
        append(tr, "td", format_currency(amount, invoices[0].currency), "text-right");
    }
    const cwt = invoices.reduce((total, invoice) => total + flt(invoice.recognized_cwt, 2), 0);
    append(panel, "div", __("Total CWT already recognized: {0}", [format_currency(flt(cwt, 2), invoices[0].currency)]), "mt-2 font-weight-bold");
}
function receipt_update_invoice_options(frm, rows) {
    receipt_render_invoice_taxes(frm, rows);
    receipt_update_underpayments(frm, rows);
    receipt_render_unapplied(frm);
    const grid = frm.get_field("references").grid;
    const available = (rows || []).filter(r => receipt_available_balance(frm, r) > 0);
    grid.update_docfield_property("invoice_number", "options", [...new Set(available.map(r => r.invoice_number))]);
    // Keep the selected invoice available only in its own row's editor.
    for (const gr of grid.grid_rows || []) {
        if (!gr.doc) continue;
        const options = (rows || []).filter(r => receipt_available_balance(frm, r, gr.doc) > 0 ||
            r.reference_name === gr.doc.reference_name).map(r => r.invoice_number);
        const values = [...new Set(options)];
        const df = (gr.docfields || []).find(f => f.fieldname === "invoice_number");
        if (df) df.options = values;
        const control = gr.on_grid_fields_dict?.invoice_number;
        if (control) { control.df.options = values; control.set_data(values); }
        const expanded = gr.grid_form?.fields_dict?.invoice_number;
        if (expanded) { expanded.df.options = values; expanded.set_data(values); }
    }
}
function receipt_render_settlement_summary(frm, rows, required) {
    const wrapper = frm.get_field("underpayment_breakdown").grid.wrapper.get(0);
    if (!wrapper) return;
    wrapper.querySelector(".receipt-settlement-summary")?.remove();
    const selected = new Set((frm.doc.references || []).map(r => r.reference_name).filter(Boolean));
    const invoices = (rows || []).filter(r => selected.has(r.reference_name));
    if (!invoices.length) return;
    const append = (parent, tag, value, cls) => {
        const el = document.createElement(tag);
        if (value != null) el.textContent = value;
        if (cls) el.className = cls;
        parent.appendChild(el);
        return el;
    };
    const panel = append(wrapper, "div", null, "receipt-settlement-summary border rounded p-3 mb-3");
    wrapper.prepend(panel);
    append(panel, "div", __("Invoice Settlement Summary"), "font-weight-bold mb-2");
    const table = append(panel, "table", null, "table table-sm table-bordered mb-2");
    const header = append(append(table, "thead"), "tr");
    for (const label of [__("Invoice Number"), __("Outstanding"), __("Applied"), __("Remaining"), __("Underpayment Required"), __("Classified"), __("Unclassified")]) append(header, "th", label);
    const body = append(table, "tbody");
    let outstanding = 0, applied = 0, remaining = 0, underpayment = 0, classified = 0, unclassified = 0;
    for (const invoice of invoices) {
        const balance = flt(invoice.outstanding_amount, 2);
        const allocation = flt((frm.doc.references || []).filter(r => r.reference_name === invoice.reference_name)
            .reduce((sum, r) => sum + flt(r.allocated_amount, 2), 0), 2);
        const residual = flt(balance - allocation, 2);
        const due = required[invoice.reference_name] || 0;
        const tr = append(body, "tr");
        append(tr, "td", invoice.invoice_number);
        const encoded = flt((frm.doc.underpayment_breakdown || []).filter(r =>
            r.sales_invoice === invoice.reference_name && r.underpayment_type && flt(r.amount) > 0)
            .reduce((sum, r) => sum + flt(r.amount, 2), 0), 2);
        const missing = flt(due - encoded, 2);
        for (const amount of [balance, allocation, residual, due, encoded, missing]) append(tr, "td", format_currency(amount, invoice.currency, 2), "text-right");
        outstanding += balance; applied += allocation; remaining += residual; underpayment += due;
        classified += encoded; unclassified += Math.abs(missing);
    }
    const total = append(body, "tr", null, "font-weight-bold");
    append(total, "td", __("Total"));
    for (const amount of [outstanding, applied, remaining, underpayment, classified, unclassified]) append(total, "td", format_currency(flt(amount, 2), invoices[0].currency, 2), "text-right");
    append(panel, "div", unclassified > 0
        ? __("Underpayment classification difference: {0}", [format_currency(flt(unclassified, 2), invoices[0].currency, 2)])
        : underpayment > 0 ? __("All required underpayments classified.") : __("No new underpayment classification required."),
        unclassified > 0 ? "text-warning font-weight-bold" : "text-muted");
    append(panel, "div", __("Calculated across all payment instruments. Final amounts are validated by the server before posting."), "text-muted small");
}
function receipt_underpayment_display(frm) {
    const grid = frm.get_field("underpayment_breakdown").grid;
    grid.update_docfield_property("sales_invoice", "label", __("Invoice Number"));
    grid.update_docfield_property("sales_invoice", "formatter", value => {
        const ref = (frm.doc.references || []).find(r => r.reference_name === value);
        return frappe.utils.escape_html(ref?.invoice_number || value || "");
    });
    frm.set_query("sales_invoice", "underpayment_breakdown", () => ({
        query: "qcmc_logic.qcmc_logics.doctype.collection_receipt.collection_receipt.search_receipt_invoices",
        filters: {company: frm.doc.company, customer: frm.doc.customer,
            posting_date: frm.doc.posting_date, underpayment_names: Object.keys(frm._receipt_underpayment_required || {})}
    }));
    grid.refresh();
}
function receipt_update_underpayments(frm, rows) {
    if (frm.doc.docstatus !== 0) return;
    const required = {};
    for (const invoice of rows || []) {
        if (!invoice.underpayment_eligible) continue;
        const applied = (frm.doc.references || []).filter(r => r.reference_name === invoice.reference_name)
            .reduce((sum, r) => sum + flt(r.allocated_amount, 2), 0);
        const residual = flt(invoice.outstanding_amount - applied, 2);
        if (applied > 0 && residual > 0) required[invoice.reference_name] = residual;
    }
    frm._receipt_underpayment_required = required;
    let changed = false;
    for (const row of [...(frm.doc.underpayment_breakdown || [])]) {
        if (row.sales_invoice && !required[row.sales_invoice]) {
            frappe.model.clear_doc(row.doctype, row.name);
            changed = true;
        }
    }
    for (const [name, amount] of Object.entries(required)) {
        const existing = (frm.doc.underpayment_breakdown || []).filter(r => r.sales_invoice === name);
        if (existing.length === 1 && flt(existing[0].amount, 2) !== amount) {
            existing[0].amount = amount;
            changed = true;
        }
    }
    receipt_underpayment_display(frm);
    receipt_render_settlement_summary(frm, rows, required);
    if (changed) frm.dirty();
}
function receipt_refresh_underpayment_summary(frm) {
    if (frm.doctype !== "Collection Receipt" || frm.doc.docstatus !== 0) return;
    receipt_render_settlement_summary(frm, frm._receipt_invoice_rows || [], frm._receipt_underpayment_required || {});
}
frappe.ui.form.on("Payment Entry Underpayment", {
    amount(frm) { receipt_refresh_underpayment_summary(frm); },
    underpayment_type(frm) { receipt_refresh_underpayment_summary(frm); },
    underpayment_breakdown_remove(frm) { receipt_refresh_underpayment_summary(frm); },
    sales_invoice(frm, cdt, cdn) {
        if (frm.doctype !== "Collection Receipt" || frm.doc.docstatus !== 0) return;
        const row = locals[cdt][cdn];
        const required = frm._receipt_underpayment_required || {};
        if (!row.sales_invoice) return;
        if (!required[row.sales_invoice]) {
            frappe.model.set_value(cdt, cdn, "sales_invoice", "");
            frappe.msgprint(__("Select an invoice with a remaining underpayment in this receipt."));
            return;
        }
        const other = (frm.doc.underpayment_breakdown || []).filter(r => r !== row && r.sales_invoice === row.sales_invoice)
            .reduce((sum, r) => sum + flt(r.amount, 2), 0);
        return frappe.model.set_value(cdt, cdn, "amount", Math.max(0, flt(required[row.sales_invoice] - other, 2)));
    }
});
function receipt_clear_reference(row) {
    row.reference_name = "";
    row.invoice_number = "";
    row.outstanding_amount = 0;
    row.document_date = null;
    row.allocated_amount = 0;
}
async function receipt_load_invoice_options(frm) {
    if (frm.doc.docstatus !== 0) return [];
    const company = frm.doc.company, customer = frm.doc.customer, date = frm.doc.posting_date;
    const key = JSON.stringify([company, customer, date]);
    const token = (frm._receipt_invoice_options_token || 0) + 1;
    frm._receipt_invoice_options_token = token;
    const grid = frm.get_field("references").grid;
    if (!company || !customer || !date) {
        frm._receipt_invoice_rows = [];
        receipt_render_invoice_taxes(frm, []);
        grid.update_docfield_property("invoice_number", "options", []);
        return [];
    }
    const response = await frm.call("outstanding_invoices");
    if (frm._receipt_invoice_options_token !== token ||
        key !== JSON.stringify([frm.doc.company, frm.doc.customer, frm.doc.posting_date])) return [];
    const rows = response.message || [];
    frm._receipt_invoice_rows = rows;
    frm._receipt_invoice_options_key = key;
    receipt_update_invoice_options(frm, rows);
    return rows;
}
async function receipt_select_invoice_number(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    const number = String(row.invoice_number || "").trim();
    row.reference_name = "";
    row.outstanding_amount = 0;
    row.document_date = null;
    if (!number) {
        receipt_clear_reference(row);
        await receipt_refresh_reference_balances(frm);
        return;
    }
    const key = JSON.stringify([frm.doc.company, frm.doc.customer, frm.doc.posting_date]);
    let rows = frm._receipt_invoice_options_key === key ? frm._receipt_invoice_rows : await receipt_load_invoice_options(frm);
    if (String(row.invoice_number || "").trim() !== number ||
        key !== JSON.stringify([frm.doc.company, frm.doc.customer, frm.doc.posting_date]) ||
        !(frm.doc.references || []).includes(row)) return;
    const matches = (rows || []).filter(r => String(r.invoice_number).toLowerCase() === number.toLowerCase());
    if (matches.length !== 1) {
        frappe.msgprint(matches.length ? __("Multiple outstanding invoices have this invoice number. Resolve the duplicate before allocating.") :
            __("No eligible outstanding invoice matches this invoice number."));
        receipt_clear_reference(row);
        await receipt_refresh_reference_balances(frm);
        return;
    }
    const available = receipt_available_balance(frm, matches[0], row);
    if (available <= 0) {
        receipt_clear_reference(row);
        frappe.msgprint(__("This invoice has no remaining balance available for allocation."));
        await receipt_refresh_reference_balances(frm);
        return;
    }
    row.allocated_amount = Math.min(Math.max(0, flt(row.allocated_amount, 2)), available);
    row.reference_doctype = "Sales Invoice";
    row.reference_name = matches[0].reference_name;
    row.invoice_number = matches[0].invoice_number;
    row.document_date = matches[0].document_date;
    await receipt_refresh_reference_balances(frm);
}
async function receipt_refresh_reference_balances(frm) {
    if (frm.doc.docstatus !== 0 || !frm.doc.company || !frm.doc.customer || !frm.doc.posting_date) return;
    const token = (frm._receipt_balance_token || 0) + 1;
    frm._receipt_balance_token = token;
    const company = frm.doc.company, customer = frm.doc.customer, date = frm.doc.posting_date;
    if (!(frm.doc.references || []).some(row => row.reference_name)) {
        frm.refresh_field("references");
        receipt_update_invoice_options(frm, frm._receipt_invoice_rows || []);
        await frm.set_value("total_allocated", 0);
        return;
    }
    const response = await frm.call("outstanding_invoices");
    if (frm._receipt_balance_token !== token || frm.doc.company !== company ||
        frm.doc.customer !== customer || frm.doc.posting_date !== date || frm.doc.docstatus !== 0) return;
    const invoices = new Map((response.message || []).map(row => [row.reference_name, row]));
    const remaining = new Map([...invoices].map(([name,row]) => [name, flt(row.outstanding_amount, 2)]));
    let total = 0;
    for (const row of frm.doc.references || []) {
        const invoice = row.reference_doctype === "Sales Invoice" && invoices.get(row.reference_name);
        const balance = invoice ? remaining.get(row.reference_name) : 0;
        const amount = flt(row.allocated_amount, 2);
        row.outstanding_amount = balance;
        row.document_date = invoice ? invoice.document_date : null;
        if (invoice) row.invoice_number = invoice.invoice_number;
        if (invoice) remaining.set(row.reference_name, flt(balance - amount, 2));
        total += amount;
    }
    frm._receipt_invoice_rows = response.message || [];
    frm._receipt_invoice_options_key = JSON.stringify([company, customer, date]);
    frm.refresh_field("references");
    receipt_update_invoice_options(frm, frm._receipt_invoice_rows);
    await frm.set_value("total_allocated", flt(total, 2));
    frm.dirty();
}
frappe.ui.form.on("Collection Receipt Reference", {
    references_add(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (!row.reference_doctype) frappe.model.set_value(cdt, cdn, "reference_doctype", "Sales Invoice");
    },
    invoice_number(frm, cdt, cdn) { return receipt_select_invoice_number(frm, cdt, cdn); },
    reference_name(frm) { return receipt_refresh_reference_balances(frm); },
    reference_doctype(frm) { return receipt_refresh_reference_balances(frm); },
    async allocated_amount(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const key = JSON.stringify([frm.doc.company, frm.doc.customer, frm.doc.posting_date]);
        const rows = frm._receipt_invoice_options_key === key ? frm._receipt_invoice_rows : await receipt_load_invoice_options(frm);
        if (!(frm.doc.references || []).includes(row) ||
            key !== JSON.stringify([frm.doc.company, frm.doc.customer, frm.doc.posting_date])) return;
        const invoice = (rows || []).find(r => r.reference_name === row.reference_name);
        const available = invoice ? Math.max(0, receipt_available_balance(frm, invoice, row)) : 0;
        const amount = flt(row.allocated_amount, 2);
        if (amount > available || amount < 0) {
            row.allocated_amount = 0;
            frappe.msgprint(__("Applied amount must be positive and cannot exceed the available invoice balance of {0}.", [format_currency(available)]));
        }
        await receipt_refresh_reference_balances(frm);
    },
    instrument_key(frm) { return receipt_refresh_reference_balances(frm); },
    references_remove(frm) { return receipt_refresh_reference_balances(frm); },
    references_move(frm) { return receipt_refresh_reference_balances(frm); }
});
function receipt_invoice_query(frm) {
    return {
        query: "qcmc_logic.qcmc_logics.doctype.collection_receipt.collection_receipt.search_receipt_invoices",
        filters: {company: frm.doc.company, customer: frm.doc.customer, posting_date: frm.doc.posting_date}
    };
}
function receipt_check_number(row) {
    return row.reference_no || row.mode_of_payment || __("Payment");
}
function receipt_instrument_options(frm) {
    for (const row of frm.doc.instruments || []) {
        if (!row.instrument_key && frm.doc.docstatus === 0) {
            row.instrument_key = row.name;
            frm.dirty();
        }
    }
    const choices = (frm.doc.instruments || []).filter(r => r.instrument_key).map(r => ({
        value: r.instrument_key,
        label: receipt_instrument_label(r)
    }));
    for (const table of ["references", "deductions", "taxes"]) {
        const grid = frm.get_field(table).grid;
        grid.update_docfield_property("instrument_key", "fieldtype", "Select");
        const options = (frm.doc.instruments || []).filter(r => r.instrument_key).map(r => ({
            value: r.instrument_key,
            label: receipt_check_number(r) + " / " + r.idx
        }));
        grid.update_docfield_property("instrument_key", "options", [{value:"", label:""}, ...options]);
        grid.update_docfield_property("instrument_key", "formatter", value => {
            const instrument = (frm.doc.instruments || []).find(r => r.instrument_key === value);
            return instrument ? frappe.utils.escape_html(receipt_check_number(instrument)) : "";
        });
        grid.refresh();
    }
}
frappe.ui.form.on("Collection Receipt Instrument", {
    instruments_add(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (!row.instrument_key) {
            frappe.model.set_value(cdt, cdn, "instrument_key", row.name);
        }
        receipt_instrument_options(frm);
        receipt_update_total_received(frm);
        receipt_render_unapplied(frm);
    },
    async sales_taxes_and_charges_template(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const template = row.sales_taxes_and_charges_template;
        const key = row.instrument_key;
        const company = frm.doc.company;
        if (!key || !company || frm.doc.docstatus !== 0) return;
        let taxes = [];
        if (template) {
            const details = await frappe.db.get_value("Sales Taxes and Charges Template", template, ["company", "disabled"]);
            if (details.message?.company !== company || Number(details.message?.disabled)) {
                frappe.msgprint(__("Choose an enabled template belonging to the receipt company."));
                return;
            }
            taxes = await frappe.xcall("erpnext.controllers.accounts_controller.get_taxes_and_charges", {
                master_doctype: "Sales Taxes and Charges Template",
                master_name: template
            });
        }
        if (frm.doc.company !== company || !(frm.doc.instruments || []).includes(row) ||
            row.sales_taxes_and_charges_template !== template || row.instrument_key !== key) return;
        const replace = () => {
            if (row.sales_taxes_and_charges_template !== template || frm.doc.company !== company ||
                !(frm.doc.instruments || []).includes(row)) return;
            for (const tax of [...(frm.doc.taxes || [])]) {
                if (tax.instrument_key === key) frappe.model.clear_doc(tax.doctype, tax.name);
            }
            for (const tax of taxes || []) {
                const child = frm.add_child("taxes");
                for (const field of ["account_head", "description", "rate", "tax_amount", "included_in_paid_amount", "add_deduct_tax", "row_id", "cost_center", "project"]) {
                    if (tax[field] != null) child[field] = tax[field];
                }
                child.instrument_key = key;
                child.charge_type = tax.charge_type === "On Net Total" ? "On Paid Amount" : tax.charge_type;
                child.add_deduct_tax = tax.add_deduct_tax || "Add";
            }
            frm.refresh_field("taxes");
            frm.dirty();
        };
        replace();
    },
    async mode_of_payment(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        receipt_instrument_options(frm);
        await frappe.model.set_value(cdt, cdn, "bank_account", "");
        await frappe.model.set_value(cdt, cdn, "bank", "");
        await receipt_set_payment_account(frm, row, true);
    },
    async bank(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const company = frm.doc.company, bank = row.bank;
        if (!company || !bank) {
            if (row.bank_account) await frappe.model.set_value(cdt, cdn, "bank_account", "");
            return;
        }
        if (row.bank_account) {
            const current = await frappe.db.get_value("Bank Account", row.bank_account, "bank");
            if (frm.doc.company !== company || row.bank !== bank) return;
            if (current.message?.bank === bank) return;
            await frappe.model.set_value(cdt, cdn, "bank_account", "");
        }
        const accounts = await frappe.db.get_list("Bank Account", {
            filters: {company, bank, is_company_account: 1, disabled: 0},
            fields: ["name"], limit: 2
        });
        if (frm.doc.company !== company || row.bank !== bank || row.bank_account) return;
        if (accounts.length === 1) {
            await frappe.model.set_value(cdt, cdn, "bank_account", accounts[0].name);
        } else if (accounts.length > 1) {
            frappe.show_alert({message: __("Select the Company Bank Account for this bank."), indicator: "orange"});
        } else {
            frappe.show_alert({message: __("No enabled company bank account found for this bank."), indicator: "orange"});
        }
    },
    async bank_account(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const company = frm.doc.company, selected = row.bank_account;
        if (!selected) {
            if (row.bank && company) await receipt_set_payment_account(frm, row, true);
            return;
        }
        const info = await frappe.db.get_value("Bank Account", selected,
            ["company", "bank", "account", "is_company_account", "disabled"]);
        if (frm.doc.company !== company || row.bank_account !== selected) return;
        const data = info.message || {};
        if (data.company !== company || !Number(data.is_company_account) || Number(data.disabled) || !data.account) {
            await frappe.model.set_value(cdt, cdn, "bank_account", "");
            frappe.throw(__("Select an enabled company bank account with a linked GL account."));
        }
        await frappe.model.set_value(cdt, cdn, "paid_to", data.account);
        await frappe.model.set_value(cdt, cdn, "bank", data.bank);
    },
    reference_no(frm) { receipt_instrument_options(frm); },
    paid_amount(frm) {
        receipt_instrument_options(frm);
        receipt_update_total_received(frm);
        receipt_render_unapplied(frm);
    },
    instrument_key(frm) { receipt_instrument_options(frm); },
    instruments_remove(frm) {
        receipt_instrument_options(frm);
        receipt_update_total_received(frm);
        receipt_render_unapplied(frm);
    }
});
