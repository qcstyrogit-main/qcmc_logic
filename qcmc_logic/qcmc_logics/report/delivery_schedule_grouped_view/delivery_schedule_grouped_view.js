frappe.query_reports["Delivery Schedule - Grouped View"] = {
    filters: [
        {fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1, default: frappe.defaults.get_user_default("Company")},
        {fieldname: "delivery_date", label: __("Delivery Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today()},
        {fieldname: "coordinator", label: __("Coordinator (SO Owner)"), fieldtype: "Link", options: "User"}
    ]
};
