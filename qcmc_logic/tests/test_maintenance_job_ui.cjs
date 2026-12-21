const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
let events;
const context = {
    __: value => value,
    frappe: {
        ui: {form: {on: (doctype, handlers) => { events = handlers; }}},
        user_roles: [],
    },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, "../public/js/maintenance_job_order.js"), "utf8"), context);
const route = {initial: "Draft", creator: "Production - STCLA", roles: {
    Draft: "Production - STCLA", Submitted: "Production Foreman - STCLA",
    Active: "Maintenance - STCLA", Completed: "Maintenance - STCLA", VOS: "Maintenance - STCLA",
}};
function form(state, isNew, section = "STA CLARA - PRODUCTION") {
    const fields = ["section", "company", "work_instruction", "breakdown_code", "job_report", "completed_on"];
    return {
        doc: {section, workflow_state: state},
        is_new: () => isNew,
        maintenance_config: {routes: {"STA CLARA - PRODUCTION": route}},
        meta: {fields: fields.map(fieldname => ({fieldname}))},
        fields_dict: {}, properties: {}, queries: {},
        set_query(field, callback) { this.queries[field] = callback; },
        set_df_property(field, prop, value) { this.properties[field] = value; },
        page: {set_indicator() {}},
    };
}
context.frappe.user_roles = ["Production - STCLA"];
for (const section of ["", "GUYONG - PRODUCTION"]) {
    const frm = form("Draft", true, section);
    events.refresh(frm);
    assert.equal(frm.properties.section, 0, "New users must be able to choose their section");
    assert.equal(frm.properties.job_report, 1);
}
context.frappe.user_roles = ["Maintenance - STCLA"];
const active = form("Active", false);
events.refresh(active);
assert.equal(active.properties.job_report, 0);
assert.equal(active.properties.work_instruction, 0);
assert.equal(active.properties.company, 1);
assert.equal(active.properties.section, 1);
context.frappe.user_roles = ["Maintenance - MC"];
const wrong = form("Active", false);
events.refresh(wrong);
assert.equal(wrong.properties.job_report, 1, "Wrong-site Maintenance must not encode Job Reports");
context.frappe.user_roles = ["Maintenance - STCLA"];
for (const state of ["Completed", "VOS"]) {
    const frm = form(state, false);
    events.refresh(frm);
    assert.ok(Object.values(frm.properties).every(value => value === 1), "Terminal jobs must be read-only");
}
console.log("Maintenance Job Order UI controls: passed");
(async () => {
    context.frappe.call = async () => ({message: {
        routes: {}, sections: [], motorpool_use_machine_shop: true,
        motorpool_location_required: false,
    }});
    const frm = form("Draft", true, "");
    let notice;
    let button;
    let destination;
    frm.set_intro = text => { notice = text; };
    frm.add_custom_button = (label, action) => { button = {label, action}; };
    context.frappe.set_route = (...parts) => { destination = parts; };
    await events.setup(frm);
    const itemFilter = frm.queries.item().filters.custom_inventory_group;
    assert.equal(itemFilter[0], "in");
    assert.deepEqual(Array.from(itemFilter[1]), ["MACHINE", "MOULD"]);
    assert.match(notice, /Machine Shop Job Request/);
    assert.match(notice, /Edsa - Motorpool/);
    assert.equal(button.label, "Machine Shop Job Request");
    button.action();
    assert.deepEqual(destination, ["List", "Machine Shop Job Request"]);
    console.log("EDSA Machine Shop navigation: passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
