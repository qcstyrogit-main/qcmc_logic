frappe.ui.form.on("Maintenance Job Order", {
    async setup(frm) {
        const response = await frappe.call({
            method: "qcmc_logic.customs.maintenance_job_order.get_form_config",
        });
        frm.maintenance_config = response.message;
        if (frm.is_new()) {
            frm.set_df_property("section", "options", ["", ...frm.maintenance_config.sections].join("\n"));
            if (!frm.doc.section && frm.maintenance_config.motorpool_qc_section) {
                await frm.set_value("section", frm.maintenance_config.motorpool_qc_section);
            }
            if (frm.maintenance_config.motorpool_use_machine_shop) {
                frm.set_intro(__("EDSA Motorpool requests use Machine Shop Job Request, section Edsa - Motorpool."), "blue");
                frm.add_custom_button(__("Machine Shop Job Request"), () => {
                    frappe.set_route("List", "Machine Shop Job Request");
                });
            }
            if (frm.maintenance_config.motorpool_location_required) {
                frm.set_intro(__("Motorpool QC requests require a configured requestor location: Guyong/SMB or Sta. Clara/STCLA. Set Employee Location or User Location."), "orange");
            }
            const route = frm.maintenance_config.routes[frm.doc.section];
            if (route) await frm.set_value("workflow_state", route.initial);
        }
        maintenance_job_edit_control(frm);
    },
    onload(frm) {
        if (frm.is_new()) {
            if (!frm.doc.document_date) frm.set_value("document_date", frappe.datetime.get_today());
            if (!frm.doc.requested_by) frm.set_value("requested_by", frappe.session.user_fullname);
        }
    },
    refresh: maintenance_job_edit_control,
    async section(frm) {
        const route = frm.maintenance_config?.routes[frm.doc.section];
        if (frm.is_new() && route) await frm.set_value("workflow_state", route.initial);
        maintenance_job_edit_control(frm);
    },
    workflow_state: maintenance_job_edit_control,
});

function maintenance_job_edit_control(frm) {
    const section = (frm.doc.section || "").trim().toUpperCase();
    const route = frm.maintenance_config?.routes[section];
    const state = frm.doc.workflow_state || route?.initial || "Draft";
    const terminal = ["Completed", "VOS"].includes(state);
    const role = frm.is_new() ? route?.creator : route?.roles[state];
    const can_edit = role && frappe.user_roles.includes(role) && !terminal;
    frm._maintenance_read_only = frm._maintenance_read_only || {};
    frm.meta.fields.forEach((df) => {
        if (!(df.fieldname in frm._maintenance_read_only)) {
            frm._maintenance_read_only[df.fieldname] = df.read_only || 0;
        }
        // Keep Section selectable before a route exists; never lock new users out.
        let locked = df.fieldname === "section" && frm.is_new() ? false : !can_edit;
        if (df.fieldname === "section" && !frm.is_new()) locked = true;
        if (state === "Active" && !["work_instruction", "breakdown_code", "activity_log"].includes(df.fieldname)) locked = true;
        if (df.fieldname === "activity_log" && (frm.is_new() || state !== "Active")) locked = true;
        frm.set_df_property(df.fieldname, "read_only", locked ? 1 : frm._maintenance_read_only[df.fieldname]);
    });
    const grid = frm.fields_dict.activity_log?.grid;
    if (grid) {
        grid.cannot_delete_rows = true;
        // Persisted entries are immutable. Maintenance may append new entries.
        grid.grid_rows?.forEach((row) => {
            if (row.doc.logged_on) row.toggle_editable("activity", false);
        });
    }
    const colors = {Draft: "orange", Submitted: "blue", Active: "green", Completed: "green", VOS: "purple"};
    frm.page.set_indicator(state === "VOS" ? __("VOS — Valid Out of Service") : __(state), colors[state] || "gray");
}
