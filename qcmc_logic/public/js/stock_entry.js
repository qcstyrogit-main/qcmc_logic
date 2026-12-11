frappe.provide("qcmc_logic.stock_entry");

qcmc_logic.stock_entry.supported_purposes = new Set([
    "Material Transfer for Manufacture",
    "Material Consumption for Manufacture",
    "Manufacture",
]);

qcmc_logic.stock_entry.job_card_required_purposes = new Set([
    "Material Transfer for Manufacture",
    "Manufacture",
]);

frappe.ui.form.on("Stock Entry", {
    setup(frm) {
        qcmc_logic.stock_entry.setup_manufacture_row_lock(frm);
        qcmc_logic.stock_entry.apply_manufacturing_warehouse_queries(frm);
        qcmc_logic.stock_entry.watch_manufacturing_pick_action(frm);
        qcmc_logic.stock_entry.watch_material_issue_stage(frm);
    },

    refresh(frm) {
        frappe.require("/assets/qcmc_logic/js/picking_status_form.js", () => {
            qcmc_logic.picking_status.refresh(frm);
        });
        qcmc_logic.stock_entry.apply_manufacturing_warehouse_queries(frm);
        qcmc_logic.stock_entry.apply_job_card_field_rules(frm);
        qcmc_logic.stock_entry.add_job_card_button(frm);
        qcmc_logic.stock_entry.refresh_manufacture_row_locks(frm);
        qcmc_logic.stock_entry.refresh_warehouse_code(frm);
        qcmc_logic.stock_entry.add_manufacturing_pick_action(frm);
        qcmc_logic.stock_entry.set_manufacturing_connection_visibility(frm);
        qcmc_logic.stock_entry.add_material_issue_source_attribution(frm);
        qcmc_logic.stock_entry.refresh_material_issue_stage(frm);
    },

    company(frm) {
        qcmc_logic.stock_entry.apply_manufacturing_warehouse_queries(frm);
    },

    production_item(frm) {
        qcmc_logic.stock_entry.apply_manufacturing_warehouse_queries(frm);
    },

    purpose(frm) {
        qcmc_logic.stock_entry.apply_manufacturing_warehouse_queries(frm);
        qcmc_logic.stock_entry.apply_job_card_field_rules(frm);
        qcmc_logic.stock_entry.add_job_card_button(frm);
        qcmc_logic.stock_entry.refresh_manufacture_row_locks(frm);
        qcmc_logic.stock_entry.refresh_warehouse_code(frm);
        qcmc_logic.stock_entry.add_manufacturing_pick_action(frm);
        qcmc_logic.stock_entry.set_manufacturing_connection_visibility(frm);
    },

    stock_entry_type(frm) {
        qcmc_logic.stock_entry.apply_job_card_field_rules(frm);
        qcmc_logic.stock_entry.add_manufacturing_pick_action(frm);
        qcmc_logic.stock_entry.set_manufacturing_connection_visibility(frm);
    },

    to_warehouse(frm) {
        qcmc_logic.stock_entry.refresh_warehouse_code(frm);
    },
    after_save(frm) {
        qcmc_logic.stock_entry.refresh_material_issue_stage(frm);
    },
});

// Material Issue and Material Transfer for Manufacture use a staged menu: Pick -> Submit, then no
// draft actions after stock has been issued. Other Stock Entry types are untouched.
qcmc_logic.stock_entry.apply_material_issue_stage = function(frm) {
    if (!qcmc_logic.stock_entry.is_supported_pick(frm)) return;
    const stage = frm.__qcmc_material_issue_stage || "loading";
    const $actions = frm.page?.actions;
    const ready = stage === "submit" && frm.doc.docstatus === 0;
    if ($actions?.length) {
        const has_submit = $actions.find("li > a.dropdown-item .menu-item-label")
            .filter(function() { return $(this).text().trim() === __("Submit"); }).length > 0;
        if (ready && !has_submit) {
            // Use the native Frappe confirmation and before_submit hooks.
            frm.page.add_action_item(__("Submit"), () => {
                if (frm.is_dirty()) {
                    frappe.msgprint(__("Save your changes before submitting this Stock Entry."));
                    return;
                }
                return frm.savesubmit();
            });
        }
        $actions.find("li > a.dropdown-item").each(function() {
            const $link = $(this);
            const label = $link.find(".menu-item-label").first().text().trim();
            if (label === __("Create Pick List")) {
                $link.closest("li").toggle(stage === "pick" && !frm.is_dirty());
            } else if (label === __("Submit")) {
                $link.closest("li").toggle(ready);
            }
        });
    }
    // Both supported Stock Entry types use one Actions dropdown for Submit and Cancel.
    // Preserve Frappe's own permissions, confirmation and linked-document checks.
    if (frm.doc.docstatus === 0 && frm.page?.btn_primary?.length) {
        const $primary = frm.page.btn_primary;
        if ($primary.text().trim() === __("Submit")) $primary.addClass("hide");
    }
    if (frm.doc.docstatus === 1 && frm.page?.btn_secondary?.length) {
        const $cancel = frm.page.btn_secondary;
        if ($cancel.text().trim() === __("Cancel") &&
            !$cancel.hasClass("hide") && $cancel.is(":visible")) {
            const $existing = $actions?.find("li > a.dropdown-item .menu-item-label")
                .filter(function() { return $(this).text().trim() === __("Cancel"); });
            if (!$existing?.length) {
                frm.page.add_action_item(__("Cancel"), () => $cancel.trigger("click"));
            }
            $cancel.addClass("hide");
        }
    }
};

qcmc_logic.stock_entry.watch_material_issue_stage = function(frm) {
    if (frm.__qcmc_issue_menu_observer) return;
    const menuNode = frm.page?.actions?.[0];
    const toolbarNode = frm.page?.standard_actions?.[0];
    if (!menuNode || !toolbarNode) return;
    const observer = new MutationObserver(() =>
        qcmc_logic.stock_entry.apply_material_issue_stage(frm));
    observer.observe(menuNode, {subtree: true, childList: true});
    observer.observe(toolbarNode, {subtree: true, childList: true});
    frm.__qcmc_issue_menu_observer = observer;
};

qcmc_logic.stock_entry.refresh_material_issue_stage = async function(frm) {
    if (!qcmc_logic.stock_entry.is_supported_pick(frm)) return;
    const token = (frm.__qcmc_issue_stage_token || 0) + 1;
    frm.__qcmc_issue_stage_token = token;
    frm.__qcmc_material_issue_stage = "loading";
    qcmc_logic.stock_entry.apply_material_issue_stage(frm);
    if (frm.is_new()) return;
    const name = frm.doc.name;
    try {
        const result = await frappe.xcall(
            (qcmc_logic.stock_entry.is_manufacturing_pick(frm)
                ? "qcmc_logic.stock_entry_manufacture_pick_list.get_manufacturing_transfer_action_state"
                : "qcmc_logic.stock_entry_material_issue_pick_list.get_material_issue_action_state"),
            {stock_entry: name});
        if (frm.doc.name !== name || frm.__qcmc_issue_stage_token !== token) return;
        frm.__qcmc_material_issue_stage = result?.managed ? result.stage : "unmanaged";
    } catch (error) {
        frm.__qcmc_material_issue_stage = "loading";
        console.warn("Material Issue picking state check failed", error);
    }
    qcmc_logic.stock_entry.apply_material_issue_stage(frm);
};

qcmc_logic.stock_entry.is_manufacturing_pick = function(frm) {
    return frm.doc.stock_entry_type === "Material Transfer for Manufacture"
        && frm.doc.purpose === "Material Transfer for Manufacture";
};

qcmc_logic.stock_entry.is_material_issue_pick = function(frm) {
    return frm.doc.stock_entry_type === "Material Issue"
        && frm.doc.purpose === "Material Issue";
};

qcmc_logic.stock_entry.is_supported_pick = function(frm) {
    return qcmc_logic.stock_entry.is_manufacturing_pick(frm)
        || qcmc_logic.stock_entry.is_material_issue_pick(frm);
};

qcmc_logic.stock_entry.set_manufacturing_connection_visibility = function(frm) {
    const link = frm.dashboard?.transactions_area?.find('.document-link[data-doctype="Pick List"]');
    if (link?.length) link.toggle(qcmc_logic.stock_entry.is_supported_pick(frm));
};

qcmc_logic.stock_entry.watch_manufacturing_pick_action = function(frm) {
    if (frm.__qcmc_manufacturing_pick_watched) return;
    frm.__qcmc_manufacturing_pick_watched = true;
    // Frappe rebuilds its Actions menu when opening from List View or
    // editing an unsaved document. Reapply after both lifecycle events.
    $(frm.wrapper).on("render_complete.qcmc_manufacturing_pick", () => {
        frappe.after_ajax(() => {
            if (frm.doctype === "Stock Entry") {
                qcmc_logic.stock_entry.add_manufacturing_pick_action(frm);
                qcmc_logic.stock_entry.add_material_issue_source_attribution(frm);
                qcmc_logic.stock_entry.set_manufacturing_connection_visibility(frm);
                qcmc_logic.stock_entry.refresh_material_issue_stage(frm);
            }
        });
    });
    $(frm.wrapper).on("dirty.qcmc_manufacturing_pick", () => {
        setTimeout(() => {
            qcmc_logic.stock_entry.add_manufacturing_pick_action(frm);
            qcmc_logic.stock_entry.refresh_material_issue_stage(frm);
        }, 0);
    });
};

qcmc_logic.stock_entry.add_manufacturing_pick_action = function(frm) {
    if (frm.is_new() || frm.doc.docstatus !== 0 || !qcmc_logic.stock_entry.is_supported_pick(frm)) return;
    if (!(frm.doc.items || []).some(row => flt(row.qty) > 0)) return;
    frm.page.add_action_item(__("Create Pick List"), async () => {
        if (frm.is_dirty()) {
            frappe.msgprint(__("Save the Stock Entry before creating its Pick List."));
            return;
        }
        try {
            const method = qcmc_logic.stock_entry.is_material_issue_pick(frm)
                ? "qcmc_logic.stock_entry_material_issue_pick_list.create_pick_list_from_material_issue"
                : "qcmc_logic.stock_entry_manufacture_pick_list.create_pick_list_from_stock_entry";
            const result = await frappe.xcall(method, {stock_entry: frm.doc.name});
            if (result?.name) frappe.set_route("Form", "Pick List", result.name);
        } catch (error) {
            console.error("Manufacturing Pick List creation failed", error);
        }
    });
};

qcmc_logic.stock_entry.add_material_issue_source_attribution = function(frm) {
    if (frm.doc.docstatus !== 1 || !qcmc_logic.stock_entry.is_material_issue_pick(frm) ||
        frm.doc.pick_list) return;
    frm.page.add_action_item(__("Restore Verified Pick List"), () => {
        frappe.prompt({
            fieldname: "pick_list", fieldtype: "Link", options: "Pick List",
            label: __("Original Submitted Pick List"), reqd: 1
        }, async values => {
            await frappe.xcall(
                "qcmc_logic.stock_entry_material_issue_pick_list.restore_submitted_material_issue_pick_list",
                {stock_entry: frm.doc.name, pick_list: values.pick_list}
            );
            frappe.show_alert({message: __("Verified Pick List restored."), indicator: "green"}, 8);
            frm.reload_doc();
        }, __("Restore Original Pick List"), __("Restore"));
    });
    const rows = (frm.doc.items || []).filter(row => flt(row.qty) > 0 &&
        row.s_warehouse && !row.custom_actual_storage_location);
    if (!rows.length) return;
    frm.page.add_action_item(__("Record Source Location"), () => {
        const dialog = new frappe.ui.Dialog({
            title: __("Confirm historical Material Issue source"),
            fields: [
                {
                    fieldname: "item_row", fieldtype: "Select", reqd: 1,
                    label: __("Issued Item Row"),
                    options: rows.map(row => row.name).join("\n"),
                    default: rows[0].name,
                    description: rows.map(row =>
                        `${row.name}: ${row.item_code} — ${format_number(row.transfer_qty || row.qty)} ${row.stock_uom || row.uom}`
                    ).join(" | ")
                },
                {
                    fieldname: "storage_location", fieldtype: "Link",
                    options: "Storage Location", reqd: 1,
                    label: __("Actual Source Storage Location")
                },
                {
                    fieldname: "confirmation", fieldtype: "Check", reqd: 1,
                    label: __("I have verified that these items were physically issued from this Storage Location.")
                }
            ],
            primary_action_label: __("Record Source"),
            primary_action: async values => {
                if (!values?.confirmation) {
                    frappe.msgprint(__("Confirm the actual physical source location first."));
                    return;
                }
                await frappe.xcall(
                    "qcmc_logic.stock_entry_material_issue_pick_list.attribute_submitted_material_issue_source",
                    {stock_entry: frm.doc.name, item_row: values.item_row,
                        storage_location: values.storage_location}
                );
                dialog.hide();
                frappe.show_alert({
                    message: __("Source location recorded. Storage Location balances now include this OUT."),
                    indicator: "green"
                }, 8);
                frm.reload_doc();
            }
        });
        dialog.show();
    });
};

qcmc_logic.stock_entry.apply_manufacturing_warehouse_queries = function(frm) {
    frm.set_query("work_order", () => ({
        query: "qcmc_logic.customs.manufacturing_warehouse_access.work_order_query",
        filters: {
            company: frm.doc.company,
            production_item: frm.doc.production_item,
            bom_no: frm.doc.bom_no,
        },
    }));

    frm.set_query("bom_no", () => ({
        query: "qcmc_logic.customs.manufacturing_warehouse_access.bom_query",
        filters: {
            company: frm.doc.company,
            item: frm.doc.production_item,
        },
    }));
};

frappe.ui.form.on("Stock Entry Detail", {
    s_warehouse(frm) {
        qcmc_logic.stock_entry.refresh_warehouse_code(frm);
    },

    t_warehouse(frm, cdt, cdn) {
        qcmc_logic.stock_entry.refresh_warehouse_code(frm);
    },
});

qcmc_logic.stock_entry.refresh_warehouse_code = function(frm) {
    const warehouse_field = qcmc_logic.stock_entry.get_wh_code_warehouse_field(frm);
    if (!warehouse_field) {
        return Promise.resolve();
    }

    const warehouse = qcmc_logic.stock_entry.get_single_warehouse(frm, warehouse_field);
    if (!warehouse) {
        if (frm.doc.custom_wh_code) {
            return frm.set_value("custom_wh_code", "");
        }
        return Promise.resolve();
    }

    return frappe.db.get_value("Warehouse", warehouse, "custom_wh_code")
        .then(r => {
            const warehouse_code = r.message && r.message.custom_wh_code;
            if ((warehouse_code || "") !== (frm.doc.custom_wh_code || "")) {
                return frm.set_value("custom_wh_code", warehouse_code);
            }
        });
};

qcmc_logic.stock_entry.get_wh_code_warehouse_field = function(frm) {
    // Match the authoritative server rule. Manufacture receives the finished
    // item into the target warehouse even though it also consumes materials
    // from a source warehouse.
    if (["Material Receipt", "Manufacture"].includes(frm.doc.purpose)) {
        return "t_warehouse";
    }
    if (["Material Issue", "Send to Subcontractor"].includes(frm.doc.purpose)) {
        return "s_warehouse";
    }

    const source_visible = qcmc_logic.stock_entry.is_warehouse_field_visible(frm, "from_warehouse");
    const target_visible = qcmc_logic.stock_entry.is_warehouse_field_visible(frm, "to_warehouse");
    const source_warehouse = qcmc_logic.stock_entry.get_single_warehouse(frm, "s_warehouse");
    const target_warehouse = qcmc_logic.stock_entry.get_single_warehouse(frm, "t_warehouse");

    if (target_visible && !source_visible) {
        return "t_warehouse";
    }
    if (source_visible && !target_visible) {
        return "s_warehouse";
    }
    if (target_warehouse && !source_warehouse) {
        return "t_warehouse";
    }
    if (source_warehouse && !target_warehouse) {
        return "s_warehouse";
    }
    if (source_warehouse) {
        return "s_warehouse";
    }
    if (target_warehouse) {
        return "t_warehouse";
    }
};

qcmc_logic.stock_entry.is_warehouse_field_visible = function(frm, fieldname) {
    const field = frm.get_field(fieldname);
    if (!field) {
        return false;
    }

    return !field.df.hidden && field.disp_status !== "None" && field.$wrapper.is(":visible");
};

qcmc_logic.stock_entry.get_single_warehouse = function(frm, warehouse_field) {
    const header_field = warehouse_field === "t_warehouse" ? "to_warehouse" : "from_warehouse";
    const warehouses = new Set(
        (frm.doc.items || [])
            .map(row => row[warehouse_field])
            .filter(Boolean)
    );

    if (frm.doc[header_field]) {
        warehouses.add(frm.doc[header_field]);
    }

    return warehouses.size === 1 ? Array.from(warehouses)[0] : null;
};

qcmc_logic.stock_entry.apply_job_card_field_rules = function(frm) {
    const show_job_card = qcmc_logic.stock_entry.supported_purposes.has(frm.doc.purpose);
    const job_card_required = qcmc_logic.stock_entry.job_card_required_purposes.has(frm.doc.purpose);

    frm.toggle_display("job_card", show_job_card);
    frm.set_df_property("job_card", "read_only", 1);
    frm.set_df_property("work_order", "read_only", job_card_required ? 1 : 0);

    if (!show_job_card && frm.doc.job_card) {
        frm.set_value("job_card", "");
    }
};

qcmc_logic.stock_entry.add_job_card_button = function(frm) {
    if (!qcmc_logic.stock_entry.can_fetch_from_job_card(frm)) return;

    frm.add_custom_button(__("Job Card"), () => {
        qcmc_logic.stock_entry.open_job_card_dialog(frm);
    }, __("Get Items From"));
};

qcmc_logic.stock_entry.can_fetch_from_job_card = function(frm) {
    return frm.doc.docstatus === 0 && qcmc_logic.stock_entry.supported_purposes.has(frm.doc.purpose);
};

qcmc_logic.stock_entry.open_job_card_dialog = function(frm) {
    const dialog = new frappe.ui.Dialog({
        title: __("Select Job Card"),
        size: "extra-large",
        fields: [
            {
                fieldtype: "Data",
                fieldname: "search",
                label: __("Search Job Card"),
                onchange() {
                    qcmc_logic.stock_entry.load_job_cards(frm, dialog);
                },
            },
            {
                fieldtype: "HTML",
                fieldname: "job_cards_html",
            },
        ],
        primary_action_label: __("Get Items"),
        primary_action() {
            const selected = dialog.$wrapper.find("input[name='qcmc_job_card']:checked").val();
            if (!selected) {
                frappe.msgprint(__("Please select one Job Card."));
                return;
            }

            qcmc_logic.stock_entry.apply_job_card(frm, dialog, selected);
        },
    });

    dialog.$wrapper.on("change", "input[name='qcmc_job_card']", function() {
        dialog.set_primary_action(__("Get Items"), () => {
            qcmc_logic.stock_entry.apply_job_card(frm, dialog, this.value);
        });
    });

    dialog.show();
    qcmc_logic.stock_entry.load_job_cards(frm, dialog);
};

qcmc_logic.stock_entry.load_job_cards = function(frm, dialog) {
    const values = dialog.get_values() || {};

    frappe.call({
        method: "qcmc_logic.api.stock_entry.get_job_cards_for_stock_entry",
        args: {
            purpose: frm.doc.purpose,
            work_order: frm.doc.work_order,
            company: frm.doc.company,
            txt: values.search || "",
            page_len: 20,
        },
        freeze: true,
        callback(r) {
            const rows = r.message || [];
            dialog._qcmc_job_cards_by_name = Object.fromEntries(
                rows.map((row) => [row.name, row])
            );
            dialog.fields_dict.job_cards_html.$wrapper.html(
                qcmc_logic.stock_entry.render_job_card_rows(rows)
            );
        },
    });
};

qcmc_logic.stock_entry.render_job_card_rows = function(rows) {
    if (!rows.length) {
        return `<div class="text-muted">${__("No selectable Job Cards found.")}</div>`;
    }

    const body = rows.map((row) => {
        const disabled = row.has_pending_material ? "" : "disabled";
        const muted = row.has_pending_material ? "" : "text-muted";
        const job_card = frappe.utils.escape_html(row.name || "");
        const work_order = frappe.utils.escape_html(row.work_order || "");
        const job_card_link = job_card
            ? `<a href="/app/job-card/${encodeURIComponent(row.name)}">${job_card}</a>`
            : "";
        const work_order_link = work_order
            ? `<a href="/app/work-order/${encodeURIComponent(row.work_order)}">${work_order}</a>`
            : "";

        return `
            <tr class="${muted}">
                <td><input type="radio" name="qcmc_job_card" value="${frappe.utils.escape_html(row.name)}" ${disabled}></td>
                <td>${job_card_link}</td>
                <td>${work_order_link}</td>
                <td>${frappe.utils.escape_html(row.operation || "")}</td>
                <td>${frappe.utils.escape_html(row.workstation || "")}</td>
                <td>${frappe.utils.escape_html(row.production_item || "")}</td>
                <td class="text-right">${format_number(row.for_quantity || 0)}</td>
                <td class="text-right">${format_number(row.transferred_qty || 0)}</td>
                <td class="text-right">${format_number(row.consumed_qty || 0)}</td>
                <td class="text-right">${format_number(row.remaining_qty || 0)}</td>
                <td>${frappe.utils.escape_html(row.status || "")}</td>
            </tr>
        `;
    }).join("");

    return `
        <table class="table table-bordered table-sm">
            <thead>
                <tr>
                    <th style="width: 32px"></th>
                    <th>${__("Job Card")}</th>
                    <th>${__("Work Order")}</th>
                    <th>${__("Operation")}</th>
                    <th>${__("Workstation")}</th>
                    <th>${__("Production Item")}</th>
                    <th class="text-right">${__("Qty")}</th>
                    <th class="text-right">${__("Transferred")}</th>
                    <th class="text-right">${__("Consumed")}</th>
                    <th class="text-right">${__("Remaining")}</th>
                    <th>${__("Status")}</th>
                </tr>
            </thead>
            <tbody>${body}</tbody>
        </table>
    `;
};

qcmc_logic.stock_entry.apply_job_card = function(frm, dialog, job_card) {
    if (frm.doc.purpose === "Manufacture") {
        const selected_row = dialog._qcmc_job_cards_by_name
            && dialog._qcmc_job_cards_by_name[job_card];
        qcmc_logic.stock_entry.prompt_manufacture_quantity(dialog, job_card, selected_row);
        return;
    }

    const replace = () => qcmc_logic.stock_entry.fetch_job_card_items(frm, dialog, job_card);
    const has_items = (frm.doc.items || []).some((row) => row.item_code || row.qty);
    const changing_job_card = frm.doc.job_card && frm.doc.job_card !== job_card;

    if (has_items || changing_job_card) {
        frappe.confirm(
            __("Existing item rows will be cleared before fetching this Job Card. Continue?"),
            replace
        );
        return;
    }

    replace();
};

qcmc_logic.stock_entry.prompt_manufacture_quantity = function(dialog, job_card, selected_row) {
    const available_qty = flt(selected_row && selected_row.remaining_qty);
    if (available_qty <= 0) {
        frappe.msgprint(__("This Job Card has no unposted completed output."));
        return;
    }

    frappe.prompt(
        {
            fieldtype: "Float",
            fieldname: "qty",
            label: __("Finished Goods Quantity"),
            default: available_qty,
            reqd: 1,
            description: __("Available completed output: {0}", [format_number(available_qty)]),
        },
        (values) => {
            const qty = flt(values.qty);
            if (qty <= 0 || qty > available_qty) {
                frappe.throw(
                    __("Finished Goods Quantity must be greater than zero and not exceed {0}.", [
                        format_number(available_qty),
                    ])
                );
            }

            qcmc_logic.stock_entry.create_manufacture_entry(dialog, job_card, qty);
        },
        __("Manufacture Output"),
        __("Create")
    );
};

qcmc_logic.stock_entry.create_manufacture_entry = function(dialog, job_card, qty) {
    frappe.call({
        method: "qcmc_logic.api.stock_entry.make_manufacture_stock_entry_from_job_card",
        args: { job_card, qty },
        freeze: true,
        freeze_message: __("Creating Manufacture Stock Entry..."),
        callback(r) {
            if (!r.message) return;

            dialog.hide();
            const documents = frappe.model.sync(r.message);
            const stock_entry = documents.find((doc) => doc.doctype === "Stock Entry");
            if (stock_entry) {
                frappe.set_route("Form", "Stock Entry", stock_entry.name);
            }
        },
    });
};

qcmc_logic.stock_entry.fetch_job_card_items = function(frm, dialog, job_card) {
    frappe.call({
        method: "qcmc_logic.api.stock_entry.get_job_card_details_for_stock_entry",
        args: {
            job_card,
            purpose: frm.doc.purpose,
            work_order: frm.doc.work_order,
        },
        freeze: true,
        callback(r) {
            const details = r.message;
            if (!details) return;

            qcmc_logic.stock_entry.set_job_card_header(frm, details).then(() => {
                qcmc_logic.stock_entry.apply_job_card_field_rules(frm);
                return qcmc_logic.stock_entry.get_items(frm);
            }).then(() => {
                dialog.hide();

                if (!(frm.doc.items || []).length) {
                    frappe.msgprint(__("No pending material was returned for the selected Work Order."));
                    return;
                }

                if (details.material_transfer_scope === "Work Order" &&
                    frm.doc.purpose === "Material Transfer for Manufacture") {
                    frappe.show_alert({
                        message: __("Items were fetched from Work Order {0}. Review the quantities before saving; they are not limited to Job Card {1}.", [
                            details.work_order, details.job_card
                        ]),
                        indicator: "blue"
                    }, 12);
                }

                frm.refresh();
            });
        },
    });
};

qcmc_logic.stock_entry.set_job_card_header = function(frm, details) {
    const fields = [
        "job_card",
        "work_order",
        "bom_no",
        "from_bom",
        "fg_completed_qty",
        "from_warehouse",
        "to_warehouse",
    ];

    return fields.reduce((promise, fieldname) => {
        return promise.then(() => {
            const value = Object.prototype.hasOwnProperty.call(details, fieldname)
                ? details[fieldname]
                : null;
            return frm.set_value(fieldname, value);
        });
    }, Promise.resolve());
};

qcmc_logic.stock_entry.get_items = function(frm) {
    return frm.call({
        doc: frm.doc,
        freeze: true,
        method: "get_items",
        callback(r) {
            if (!r.exc) {
                frm.refresh_field("items");
            }
        },
    });
};

qcmc_logic.stock_entry.setup_manufacture_row_lock = function(frm) {
    $(frm.wrapper).off("grid-row-render.qcmc_manufacture");
    $(frm.wrapper).on("grid-row-render.qcmc_manufacture", (event, grid_row) => {
        if (grid_row.grid.df.fieldname !== "items") return;
        qcmc_logic.stock_entry.apply_manufacture_row_lock(frm, grid_row);
    });
};

qcmc_logic.stock_entry.refresh_manufacture_row_locks = function(frm) {
    const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
    if (!grid) return;

    const lock_structure = frm.doc.purpose === "Manufacture" && frm.doc.work_order;
    grid.cannot_add_rows = Boolean(lock_structure);
    grid.wrapper
        .find(".grid-add-row, .grid-add-multiple-rows, .grid-remove-rows")
        .toggle(!lock_structure);

    grid.grid_rows.forEach((grid_row) => {
        qcmc_logic.stock_entry.apply_manufacture_row_lock(frm, grid_row);
    });
};

qcmc_logic.stock_entry.apply_manufacture_row_lock = function(frm, grid_row) {
    const should_lock = (
        frm.doc.purpose === "Manufacture"
        && frm.doc.work_order
        && !grid_row.doc.is_finished_item
    );

    if (!should_lock) return;

    grid_row.docfields.forEach((df) => {
        if (df.fieldname && !["idx"].includes(df.fieldname)) {
            grid_row.toggle_editable(df.fieldname, false);
        }
    });

    grid_row.wrapper
        .find(".grid-delete-row, .grid-move-row, .grid-duplicate-row")
        .hide();
};

qcmc_logic.stock_entry.configure_storage_allocation = function(frm) {
    const material_receipt = frm.doc.stock_entry_type === 'Material Receipt';
    frm.set_df_property('custom_storage_allocation_section', 'hidden',
        frm.is_new() || !material_receipt || !frm.doc.custom_storage_allocation_enabled || !frm.doc.apply_putaway_rule ? 1 : 0);
    const grid = frm.fields_dict.items?.grid;
    if (grid) {
        grid._qcmc_receipt_storage_hidden ||= {};
        for (const df of grid.docfields || []) {
            if (df.options !== 'Storage Location' && df.fieldname !== 'putaway_rule') continue;
            if (!(df.fieldname in grid._qcmc_receipt_storage_hidden)) {
                grid._qcmc_receipt_storage_hidden[df.fieldname] = df.hidden || 0;
            }
            grid.update_docfield_property(df.fieldname, 'hidden', material_receipt ? 1 : grid._qcmc_receipt_storage_hidden[df.fieldname]);
        }
    }
    frm.refresh_field('custom_storage_allocation');

    // Native checkbox handling calls this function before custom field handlers.
    // Keep Material Receipt bulk and preserve native behavior for every other type.
    if (typeof erpnext !== 'undefined' && erpnext.apply_putaway_rule && !erpnext.apply_putaway_rule._qcmc_material_receipt) {
        const original = erpnext.apply_putaway_rule;
        const wrapped = function(form, ...args) {
            if (form.doc.doctype === 'Stock Entry' && form.doc.stock_entry_type === 'Material Receipt') {
                return;
            }
            return original.call(this, form, ...args);
        };
        wrapped._qcmc_material_receipt = true;
        erpnext.apply_putaway_rule = wrapped;
    }
};

frappe.ui.form.on('Stock Entry', {
    setup: qcmc_logic.stock_entry.configure_storage_allocation,
    refresh: qcmc_logic.stock_entry.configure_storage_allocation,
    stock_entry_type: qcmc_logic.stock_entry.configure_storage_allocation,
    apply_putaway_rule: qcmc_logic.stock_entry.configure_storage_allocation,
    after_save: qcmc_logic.stock_entry.configure_storage_allocation,
});
 
// Read-only legacy MRP reference selection. The existing Data fields retain
// their values; no stock items, quantities or Work Orders are generated here.
(() => {
    const supported = ["Material Transfer for Manufacture", "Material Receipt", "Manufacture"];
    function context(frm) {
        const doc = frm.doc;
        const target = doc.stock_entry_type === "Manufacture";
        const parent = target ? doc.to_warehouse : doc.from_warehouse;
        const children = (doc.items || []).filter(row => !target || !row.is_scrap_item)
            .map(row => target ? row.t_warehouse : row.s_warehouse).filter(Boolean);
        // Actual row warehouses matter; include header default only when rows have no warehouses.
        return {
            company: doc.company,
            entry_type: doc.stock_entry_type,
            warehouses: [...new Set(children.length ? children : (parent ? [parent] : []))].sort(),
        };
    }
    function safe(value) {
        return String(value ?? "").replace(/[<>&"']/g, " ").split(String.fromCharCode(13)).join(" ").split(String.fromCharCode(10)).join(" ");
    }
    function open_lookup(frm, pc) {
        if (frm.doc.docstatus !== 0 || !supported.includes(frm.doc.stock_entry_type)) return;
        const ctx = context(frm);
        if (!ctx.company) return frappe.msgprint(__("Select a company first."));
        const jo = frm.doc.custom_legacy_jo || "";
        const form = frm.doc.custom_legacy_pc_form || "";
        const manufacture = ctx.entry_type === "Manufacture";
        const posting_date = frm.doc.posting_date;
        if (manufacture && !posting_date) return frappe.msgprint(__("Select a posting date first."));
        if (manufacture && !pc) return open_lookup(frm, true);
        const signature = JSON.stringify([ctx, jo, form, posting_date, frm.doc.name]);
        const columns = pc
            ? [["pc", "PC Form"], ["jo", "Job Order"], ["item", "Item"], ["description", "Description"], ["machine", "Machine"], ["date", "Date"], ["shift", "Shift"], ["location", "Location"]]
            : manufacture ? [["jo", "Job Order"], ["item", "Item"], ["description", "Description"], ["machine", "Machine"]] : [["jo", "Job Order"], ["source", "Source"], ["item", "Item"], ["description", "Description"], ["machine", "Machine"], ["qty", "Qty"], ["status", "Status"], ["date", "Date"]];
        let results = [], selected = -1, busy = false, page = 0, lastSearch = null;
        const dialog = new frappe.ui.Dialog({
            title: pc ? __("Select Legacy PC Form") : __("Select Legacy Job Order"),
            size: "extra-large",
            fields: [
                {fieldname: "search", fieldtype: "Data", label: pc ? __("PC Form prefix") : __("Job Order number or prefix"), default: pc ? "" : manufacture ? "" : jo, hidden: manufacture && !pc ? 1 : 0},
                {fieldtype: "Column Break"},
                {fieldname: "company_context", fieldtype: "Data", label: __("Company"), default: ctx.company, read_only: 1},
                {fieldtype: "Column Break"},
                {fieldname: "warehouse_context", fieldtype: "Data", label: manufacture ? __("Posting Date / PC Form") : __("Warehouse"), default: manufacture ? posting_date + (pc ? "" : " / " + form) : ctx.warehouses.join(", "), read_only: 1},
                {fieldtype: "Section Break"},
                {fieldname: "run_search", fieldtype: "Button", label: __("Search legacy MRP"), click: () => { page = 0; run(); }},
                {fieldname: "more", fieldtype: "Button", label: __("More"), click: () => { if (!busy) { page += 1; run(true); } }},
                {fieldname: "records", fieldtype: "HTML"}
            ],
            primary_action_label: __("Use selected reference"),
            primary_action() {
                if (busy || selected < 0 || !results[selected]) return frappe.msgprint(__("Select one record first."));
                const row = results[selected];
                if (signature !== JSON.stringify([context(frm), frm.doc.custom_legacy_jo || "", frm.doc.custom_legacy_pc_form || "", frm.doc.posting_date, frm.doc.name]) || frm.doc.docstatus !== 0) {
                    return frappe.msgprint(__("Stock Entry context changed. Close and reopen the search."));
                }
                if (!pc && new Set(results.filter(r => r.jo === row.jo).map(r => r.source)).size !== 1) return frappe.msgprint(__("This Job Order number is ambiguous. Contact MIS."));
                if (pc) {
                    if (!row.jo || !row.pc) return frappe.msgprint(__("The selected row has no Job Order or PC Form. Reload the server and search again."));
                    frm.set_value({"custom_legacy_pc_form": row.pc, "custom_legacy_jo": row.jo}).then(() => dialog.hide());
                    return;
                }
                else {
                    
                    frm.set_value("custom_legacy_jo", row.jo);
                }
                dialog.hide();
            }
        });
        function render(message) {
            const host = dialog.fields_dict.records.wrapper;
            host.replaceChildren();
            const container = document.createElement("div");
            container.style.cssText = "max-height:340px;overflow:auto;border:1px solid var(--border-color);border-radius:6px";
            const table = document.createElement("table");
            table.className = "table table-bordered table-hover";
            table.style.marginBottom = "0";
            const head = table.createTHead().insertRow();
            for (const label of ["", ...columns.map(c => c[1])]) {
                const cell = document.createElement("th");
                cell.textContent = __(label);
                cell.style.cssText = "position:sticky;top:0;background:var(--subtle-fg);white-space:nowrap";
                head.appendChild(cell);
            }
            const body = table.createTBody();
            results.forEach((record, idx) => {
                const tr = body.insertRow();
                tr.style.cursor = "pointer";
                const radio = document.createElement("input");
                radio.type = "radio";
                radio.name = "qcmc-legacy-record";
                radio.setAttribute("aria-label", String(record[pc ? "pc" : "jo"]));
                tr.insertCell().appendChild(radio);
                for (const [key] of columns) tr.insertCell().textContent = String(record[key] ?? "");
                tr.addEventListener("click", () => { selected = idx; radio.checked = true; });
                radio.addEventListener("change", () => { selected = idx; });
            });
            if (!results.length) {
                const cell = body.insertRow().insertCell();
                cell.colSpan = columns.length + 1;
                cell.textContent = message;
                cell.style.cssText = "text-align:center;padding:24px";
            }
            container.appendChild(table);
            host.appendChild(container);
            const count = document.createElement("div");
            count.className = "text-muted small";
            count.style.marginTop = "8px";
            count.textContent = results.length ? String(results.length) + " " + __("matching records. Refine the prefix if necessary.") : "";
            host.appendChild(count);
        }
        async function run(append = false) {
            if (busy) return;
            const search = String(dialog.get_value("search") || "").trim();
            if (!append || search !== lastSearch) { page = 0; append = false; }
            lastSearch = search;
            busy = true;
            selected = -1;
            if (!append) results = [];
            render(__("Reading legacy MRP..."));
            try {
                const response = await frappe.call({
                    method: "qcmc_logic.integrations.legacy_stock_reference." + (pc ? "search_pc_forms" : "search_job_orders"),
                    args: {...ctx, search, page, ...(manufacture ? {posting_date} : {}), ...(!pc && manufacture ? {pc: form} : {})},
                    type: "POST", freeze: true, freeze_message: __("Reading legacy MRP...")
                });
                const incoming = Array.isArray(response.message) ? response.message : [];
                results = append ? results.concat(incoming) : incoming;
                dialog.set_df_property("more", "hidden", incoming.length < 50 ? 1 : 0);
                render(__("No matching legacy records."));
            } catch (error) {
                if (append) page = Math.max(0, page - 1);
                else results = [];
                render(__("Legacy lookup failed. Check company and warehouse or contact MIS."));
            } finally { busy = false; }
        }
        dialog.show();
        render(__("Reading legacy MRP..."));
        run();
    }
    function configure_legacy_buttons(frm) {
        const enabled = frm.doc.docstatus === 0 && supported.includes(frm.doc.stock_entry_type);
        for (const [fieldname, pc] of [["custom_legacy_jo", false], ["custom_legacy_pc_form", true]]) {
            const field = frm.fields_dict[fieldname];
            if (!field) continue;
            const wrapper = field.wrapper;
            if (!wrapper) continue;
            wrapper.querySelectorAll(".qcmc-legacy-search").forEach(el => el.remove());
            if (!enabled || (pc && frm.doc.stock_entry_type !== "Manufacture")) continue;
            const button = document.createElement("button");
            button.type = "button";
            button.className = "btn btn-xs btn-default qcmc-legacy-search";
            button.textContent = pc ? __("Find Legacy PC Form") : __("Find Legacy JO");
            button.style.marginTop = "4px";
            button.addEventListener("click", () => open_lookup(frm, pc));
            wrapper.appendChild(button);
        }
    }
    frappe.ui.form.on("Stock Entry", {
        refresh: configure_legacy_buttons,
        stock_entry_type: configure_legacy_buttons,
        onload_post_render: configure_legacy_buttons
    });
})();




