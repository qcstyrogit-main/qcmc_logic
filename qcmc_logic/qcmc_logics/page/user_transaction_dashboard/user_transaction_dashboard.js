frappe.pages["user-transaction-dashboard"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("User Transaction Dashboard"),
        single_column: true,
    });
    wrapper.transaction_dashboard = new UserTransactionDashboard(page);
};

frappe.pages["user-transaction-dashboard"].on_page_show = function (wrapper) {
    const dashboard = wrapper.transaction_dashboard;
    if (!dashboard.data && !dashboard.loading) dashboard.refresh();
    dashboard.start_live_activity();
    // Desk uses an internal scrolling container, not the window, on mobile.
    if (window.matchMedia("(max-width: 767px)").matches) {
        const scroller = document.querySelector("body > .main-section");
        if (scroller) scroller.scrollTop = 0;
    }
};

frappe.pages["user-transaction-dashboard"].on_page_hide = function (wrapper) {
    wrapper.transaction_dashboard?.stop_live_activity();
};

class UserTransactionDashboard {
    constructor(page) {
        this.page = page;
        this.sequence = 0;
        this.ready = false;
        this.data = null;
        this.loading = false;
        this.page.main.append(`
            <div class="user-transaction-dashboard" aria-busy="false">
                <div class="utd-report-heading"><div><div class="utd-eyebrow">MANAGEMENT INTELLIGENCE / ERP ACTIVITY</div><h2>Transaction Activity &amp; Adoption</h2><p>Understand who is using transaction workflows, where activity is concentrated, and where follow-up may be needed.</p></div><div class="utd-report-tag">INTERNAL MANAGEMENT REPORT</div></div>
                <div class="utd-workspace-bar">
                    <div class="utd-section-nav" aria-label="Report sections">
                        <button type="button" class="btn btn-default btn-sm" data-utd-jump="overview">Overview</button>
                        <button type="button" class="btn btn-default btn-sm" data-utd-jump="charts">Charts</button>
                        <button type="button" class="btn btn-default btn-sm" data-utd-jump="details">Detailed Report</button>
                    </div>
                    <div class="utd-report-tools">
                        <button type="button" class="btn btn-default btn-sm" data-utd-action="csv">Export CSV</button>
                        <button type="button" class="btn btn-default btn-sm" data-utd-action="print">Print Report</button>
                    </div>
                </div>
                <div class="utd-filter-shell">
                    <div class="utd-filter-heading"><div class="utd-filter-title"><strong>Report filters</strong><button type="button" class="btn btn-default btn-sm utd-mobile-filter-toggle" aria-expanded="false" aria-controls="utd-dashboard-filter-fields">Show filters <span aria-hidden="true">⌄</span></button></div><div class="utd-quick-dates" aria-label="Quick date ranges">
                        <button type="button" class="btn btn-default btn-xs" data-utd-period="today">Today</button>
                        <button type="button" class="btn btn-default btn-xs" data-utd-period="week">7 days</button>
                        <button type="button" class="btn btn-default btn-xs" data-utd-period="month">This month</button>
                        <button type="button" class="btn btn-default btn-xs" data-utd-period="previous">Last month</button>
                        <button type="button" class="btn btn-default btn-xs" data-utd-action="reset">Reset filters</button>
                    </div></div>
                    <div class="utd-filters" id="utd-dashboard-filter-fields"></div>
                </div>
                <p class="text-muted utd-description"></p>
                <p class="utd-status text-muted" role="status" aria-live="polite"></p>
                <section class="utd-live-host" aria-label="Live Desk activity"><p class="text-muted">Loading live Desk activity…</p></section>
                <div class="utd-scope-host"></div><div class="utd-cards-host"></div><div class="utd-insights-host"></div>
                <div class="utd-chart-host"></div>
                <div class="utd-results"></div>
                <div class="utd-print-report" aria-hidden="true"></div>
            </div>
        `);
        this.$root = this.page.main.find(".user-transaction-dashboard");
        this.$status = this.$root.find(".utd-status");
        this.$results = this.$root.find(".utd-results");
        this.$root.find(".utd-description").text(__(
            "Counts are recorded actions, not unique documents or productivity. Creations use document owners; edits and status transitions use Version history; workflow events use Workflow comments. Missing audit history is not reconstructed."
        ));
        const make_filter = df => {
            const parent = $("<div class='utd-filter'></div>").appendTo(this.$root.find(".utd-filters"));
            const control = frappe.ui.form.make_control({parent, df, render_input: true});
            control.refresh();
            if (df.default) control.set_input(df.default);
            if (df.fieldtype === "MultiSelectList") {
                // Native status rendering falls back to a raw identifier as HTML
                // when a selected item is absent from the current search options.
                control.update_status = () => {
                    const values = control.get_value() || [];
                    let text = control.get_placeholder_text();
                    if (values.length === 1) {
                        const option = this.filter_options(df.fieldname).find(item => item.value === values[0]);
                        text = option ? option.label : frappe.utils.escape_html(String(values[0]));
                    } else if (values.length > 1) {
                        text = frappe.utils.escape_html(__("{0} values selected", [values.length]));
                    }
                    control.set_status(text);
                };
            }
            return control;
        };
        this.date_from = make_filter({
            fieldname: "date_from", label: __("Date From"), fieldtype: "Date", reqd: 1,
            default: frappe.datetime.month_start(), change: () => this.ready && this.refresh(),
        });
        this.date_to = make_filter({
            fieldname: "date_to", label: __("Date To"), fieldtype: "Date", reqd: 1,
            default: frappe.datetime.get_today(), change: () => this.ready && this.refresh(),
        });
        this.modules = make_filter({
            fieldname: "modules", label: __("Modules"), fieldtype: "MultiSelectList",
            placeholder: __("All modules"), get_data: txt => this.filter_options("modules", txt),
            change: () => this.ready && this.apply_filters(),
        });
        this.doctypes = make_filter({
            fieldname: "doctypes", label: __("Displayed DocTypes"), fieldtype: "MultiSelectList",
            placeholder: __("All DocTypes"), get_data: txt => this.filter_options("doctypes", txt),
            change: () => this.ready && this.apply_filters(),
        });
        this.departments = make_filter({
            fieldname: "departments", label: __("Department"), fieldtype: "MultiSelectList",
            placeholder: __("All departments"), get_data: txt => this.filter_options("departments", txt),
            change: () => this.ready && this.apply_filters(),
        });
        this.users = make_filter({
            fieldname: "users", label: __("Displayed Users"), fieldtype: "MultiSelectList",
            placeholder: __("All users"), get_data: txt => this.filter_options("users", txt),
            change: () => this.ready && this.apply_filters(),
        });
        this.activity_view = make_filter({
            fieldname: "activity_view", label: __("Activity View"), fieldtype: "Select",
            options: "With Activity\nWithout Activity\nAll", default: "With Activity",
            change: () => this.ready && this.apply_filters(),
        });
        this.action_type = make_filter({
            fieldname: "action_type", label: __("Action Type"), fieldtype: "Select",
            options: "All actions\nCreated\nEdited\nSubmitted\nCancelled\nWorkflow", default: "All actions",
            change: () => this.ready && this.refresh(),
        });
        page.set_primary_action(__("Refresh"), () => this.refresh(), "refresh");
        page.add_menu_item?.(__("Export displayed table (CSV)"), () => this.export_csv());
        page.add_menu_item?.(__("Print management report"), () => this.print_report());
        this.$root.on("click", "[data-utd-jump]", event => {
            const target = $(event.currentTarget).attr("data-utd-jump");
            const selector = {overview: ".utd-cards-host", charts: ".utd-chart-host", details: ".utd-results"}[target];
            const section = this.$root.find(selector)?.[0];
            const scroller = document.querySelector("body > .main-section");
            if (!section || !scroller) return;
            const pageHead = document.querySelector("#page-user-transaction-dashboard .page-head");
            const offset = (pageHead?.getBoundingClientRect().height || 0) + 12;
            const top = scroller.scrollTop + section.getBoundingClientRect().top - scroller.getBoundingClientRect().top - offset;
            const max = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
            scroller.scrollTo({top: Math.max(0, Math.min(top, max)), behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"});
        });
        this.$root.on("click", "[data-utd-action]", event => {
            const action = $(event.currentTarget).attr("data-utd-action");
            if (action === "csv") this.export_csv();
            if (action === "print") this.print_report();
            if (action === "reset") this.reset_filters();
        });
        this.$root.on("click", ".utd-mobile-filter-toggle", event => {
            const button = $(event.currentTarget);
            const expanded = button.attr("aria-expanded") !== "true";
            button.attr("aria-expanded", String(expanded)).text(expanded ? __("Hide filters") + " ⌃" : __("Show filters") + " ⌄");
            this.$root.find(".utd-filter-shell").toggleClass("utd-mobile-filters-open", expanded);
        });
        this.$root.on("click", "[data-utd-period]", event =>
            this.set_quick_period($(event.currentTarget).attr("data-utd-period")));
        this.add_styles();
        this.ready = true;
        this.setup_management_charts();
        this.refresh();
    }

    start_live_activity() {
        if (this.live_running) return;
        this.live_running = true;
        const generation = this.live_generation = (this.live_generation || 0) + 1;
        const tick = async () => {
            if (!this.live_running || generation !== this.live_generation) return;
            if (frappe.get_route()[0] !== "user-transaction-dashboard") {
                this.stop_live_activity();
                return;
            }
            if (!document.hidden) {
                try {
                    const response = await frappe.call({
                        method: "qcmc_logic.qcmc_logics.page.user_transaction_dashboard.user_transaction_dashboard.get_live_activity",
                        silent: true, error: () => {},
                    });
                    if (!Array.isArray(response.message?.users)) throw new Error("Missing live activity");
                    if (generation === this.live_generation) this.render_live_activity(response.message.users);
                } catch (error) {
                    if (generation === this.live_generation) {
                        this.live_users = null;
                        this.$root.find("[data-utd-live-user]").css("color","var(--text-muted)").text("—");
                        this.$root.find(".utd-live-host").text(__("Live activity unavailable. Retrying automatically."));
                        this.render_live_details();
                    }
                }
            }
            if (this.live_running && generation === this.live_generation)
                this.live_timer = setTimeout(tick, 15000);
        };
        tick();
    }

    stop_live_activity() {
        this.live_running = false;
        this.live_generation = (this.live_generation || 0) + 1;
        clearTimeout(this.live_timer);
        if (this.live_detail_dialog) this.live_detail_dialog.hide();
    }

    update_live_badges() {
        if (!this.live_users) return;
        const statuses = new Map(this.live_users.map(user => [user.user, user.status]));
        const labels = {active: __("Active now"), signed_in: __("Signed in"), offline: __("No valid session")};
        const colors = {active:"var(--green-600,#198754)", signed_in:"var(--orange-600,#b86e00)", offline:"var(--text-muted)"};
        this.$root.find("[data-utd-live-user]").each(function () {
            const node = $(this);
            const status = statuses.get(node.attr("data-utd-live-user"));
            node.css({fontSize:"11px", color:colors[status] || "var(--text-muted)"}).text(status ? "● " + labels[status] : "—");
        });
    }

    live_status_options() {
        return [
            {status:"active", label:__("Active now"), detail:__("Recent Desk interaction"), description:__("Users with a recent heartbeat from a visible Desk and recent interaction.")},
            {status:"signed_in", label:__("Signed in / Idle"), detail:__("No recent heartbeat"), description:__("Users with a valid session but no recent Desk heartbeat. This does not prove someone is at their computer.")},
            {status:"offline", label:__("No valid session"), detail:__("No valid login session"), description:__("Enabled System Users without a currently valid session.")},
        ];
    }

    render_live_activity(users) {
        this.live_users = users;
        this.update_live_badges();
        const host = this.$root.find(".utd-live-host");
        const options = this.live_status_options();
        if (!host.find(".utd-live-cards").length) {
            host.empty();
            const heading = $("<div>").addClass("utd-section-heading utd-live-heading").appendTo(host);
            const title = $("<div>").appendTo(heading);
            $("<div>").addClass("utd-section-kicker").text(__("LIVE ACTIVITY")).appendTo(title);
            $("<h3>").text(__("Live Desk activity")).appendTo(title);
            $("<span>").text(__("Site-wide · refreshes every 15 seconds")).appendTo(heading);
            const cards = $("<div>").addClass("utd-cards utd-live-cards").appendTo(host);
            for (const option of options) {
                const card = $("<button>").attr({type:"button", "data-live-status":option.status, "aria-haspopup":"dialog"})
                    .addClass("utd-card utd-live-card utd-live-card-" + option.status).appendTo(cards);
                $("<span>").addClass("utd-live-card-label").text(option.label).appendTo(card);
                $("<span>").addClass("utd-card-value utd-live-value").text("—").appendTo(card);
                $("<span>").addClass("utd-live-card-description text-muted").text(option.detail).appendTo(card);
                const action = $("<span>").addClass("utd-live-card-action").appendTo(card);
                $("<span>").text(__("View details")).appendTo(action);
                $("<span>").attr("aria-hidden","true").text("›").appendTo(action);
                card.on("click", () => this.show_live_activity_details(option.status));
            }
            $("<p>").addClass("text-muted small utd-live-note").text(__("Independent of report filters. Activity indicates recent Desk interaction, not productivity.")).appendTo(host);
        }
        for (const option of options) {
            const count = users.filter(user => user.status === option.status).length;
            const card = host.find('[data-live-status="' + option.status + '"]');
            card.find(".utd-live-value").text(count.toLocaleString());
            card.attr("aria-label", option.label + ": " + count + ". " + __("View details"));
        }
        this.render_live_details();
    }

    show_live_activity_details(status) {
        const option = this.live_status_options().find(item => item.status === status);
        if (!option) return;
        if (this.live_detail_dialog) this.live_detail_dialog.hide();
        const dialog = new frappe.ui.Dialog({
            title: option.label,
            size: "large",
            fields: [{fieldtype:"HTML", fieldname:"live_details"}],
            primary_action_label: __("Close"),
            primary_action: () => dialog.hide(),
        });
        const host = dialog.fields_dict.live_details.$wrapper;
        host.addClass("utd-live-detail-dialog").empty();
        $("<p>").addClass("text-muted").text(option.description).appendTo(host);
        const search = $("<input>").attr({type:"search", placeholder:__("Search employee or user"), "aria-label":__("Search employee or user")})
            .addClass("form-control utd-live-detail-search").appendTo(host);
        const summary = $("<div>").addClass("utd-live-detail-summary text-muted").attr("aria-live","polite").appendTo(host);
        const list = $("<div>").addClass("utd-live-detail-list").attr({role:"region", "aria-label":__("Users"), tabindex:"0"}).appendTo(host);
        this.live_detail_dialog = dialog;
        this.live_detail_view = {status, search, summary, list};
        dialog.onhide = () => {
            if (this.live_detail_dialog === dialog) {
                this.live_detail_dialog = null;
                this.live_detail_view = null;
            }
        };
        dialog.$wrapper.one("hidden.bs.modal", () => dialog.$wrapper.remove());
        search.on("input", () => this.render_live_details());
        this.render_live_details();
        dialog.show();
    }

    render_live_details() {
        const view = this.live_detail_view;
        if (!view) return;
        if (!Array.isArray(this.live_users)) {
            view.summary.text(__("Live activity unavailable. Retrying automatically."));
            view.list.empty();
            return;
        }
        const rows = this.live_users.filter(user => user.status === view.status)
            .sort((a,b) => String(a.name || a.user).localeCompare(String(b.name || b.user)) || String(a.user).localeCompare(String(b.user)));
        const query = String(view.search.val() || "").trim().toLocaleLowerCase();
        const filtered = rows.filter(user => (String(user.name || "") + " " + String(user.user || "")).toLocaleLowerCase().includes(query));
        view.summary.text(__("{0} of {1} users · Live updates", [filtered.length, rows.length]));
        const scroll = view.list.scrollTop();
        view.list.empty();
        if (!filtered.length) {
            $("<p>").addClass("text-muted utd-live-empty").text(__("No matching users.")).appendTo(view.list);
            return;
        }
        for (const user of filtered) {
            const row = $("<div>").addClass("utd-live-detail-item").appendTo(view.list);
            const identity = $("<div>").addClass("utd-live-detail-identity").appendTo(row);
            $("<strong>").text(user.name || user.user).appendTo(identity);
            $("<small>").addClass("text-muted").text(user.user).appendTo(identity);
            if (view.status === "active" && Number.isFinite(user.last_seen_seconds)) {
                $("<small>").addClass("text-muted").text(__("Seen {0}s ago", [user.last_seen_seconds])).appendTo(row);
            }
        }
        view.list.scrollTop(scroll);
    }

    set_quick_period(period) {
        const today = frappe.datetime.get_today();
        let start = today, end = today;
        if (period === "week") start = frappe.datetime.add_days(today, -6);
        if (period === "month") start = frappe.datetime.month_start();
        if (period === "previous") {
            end = frappe.datetime.add_days(frappe.datetime.month_start(), -1);
            start = frappe.datetime.month_start(end);
        }
        this.ready = false;
        this.date_from.set_value(start);
        this.date_to.set_value(end);
        this.ready = true;
        this.$root.find("[data-utd-period]").removeClass("utd-period-active");
        this.$root.find('[data-utd-period="' + period + '"]').addClass("utd-period-active");
        this.refresh();
    }

    reset_filters() {
        this.ready = false;
        for (const field of [this.modules, this.doctypes, this.departments, this.users]) {
            field.set_value([]);
        }
        this.activity_view.set_value("With Activity");
        this.action_type?.set_value("All actions");
        this.ready = true;
        this.set_quick_period("month");
    }

    async setup_management_charts() {
        try {
            await frappe.require("/assets/qcmc_logic/js/user_transaction_charts.js");
            this.chart_builder = new frappe.UserTransactionCharts(this);
            if (this.data) this.chart_builder.update(this.chart_scope(this.filter_data()));
        } catch (error) {
            this.$root.find(".utd-chart-host").text(__("Management charts could not be loaded. Reload the page to retry."));
        }
    }

    selected_action_type() {
        return ({"All actions":"all", Created:"created", Edited:"edited", Submitted:"submitted", Cancelled:"cancelled", Workflow:"workflow"})[this.action_type?.get_value()] || "all";
    }

    chart_scope(filtered) {
        return {
            date_from:this.date_from.get_value(), date_to:this.date_to.get_value(), action_type:this.selected_action_type(),
            doctypes:filtered.scope_doctypes, rows:filtered.scope_rows,
            modules:this.data.doctype_modules || {}, summary:filtered.summary, data_version:this.sequence,
            selections:{modules:[...(this.modules?.get_value() || [])],
                doctypes:[...(this.doctypes?.get_value() || [])],users:[...(this.users?.get_value() || [])],
                departments:[...(this.departments?.get_value() || [])]},
        };
    }

    filter_options(kind, query = "") {
        if (!this.data) return [];
        const escape = value => frappe.utils.escape_html(String(value ?? ""));
        let options;
        if (kind === "users") {
            const selected_departments = this.departments?.get_value() || [];
            options = this.data.rows.filter(row => !selected_departments.length ||
                selected_departments.includes(row.department || "__unassigned__"))
                .map(row => ({value: row.user, label: row.employee_name, description: row.user}));
        } else if (kind === "departments") {
            options = [...new Set(this.data.rows.map(row => row.department || "__unassigned__"))]
                .sort((a, b) => a.localeCompare(b))
                .map(dept => ({value: dept, label: dept === "__unassigned__" ? __("Unassigned") : dept}));
        } else if (kind === "modules") {
            options = [...new Set(Object.values(this.data.doctype_modules || {}))].filter(Boolean).sort()
                .map(module => ({value: module, label: __(module)}));
        } else {
            const modules = this.modules.get_value() || [];
            options = this.data.doctypes.filter(dt => !modules.length || modules.includes(this.data.doctype_modules?.[dt]))
                .map(dt => ({value: dt, label: __(dt), description: this.data.doctype_modules?.[dt] || ""}));
        }
        const search = String(query || "").toLocaleLowerCase();
        return options.filter(option => `${option.label} ${option.value} ${option.description || ""}`.toLocaleLowerCase().includes(search))
            .map(option => ({...option, label: escape(option.label), description: escape(option.description)}));
    }

    filter_data() {
        const modules = this.modules?.get_value() || [];
        const selected_types = this.doctypes?.get_value() || [];
        const users = this.users?.get_value() || [];
        const departments = this.departments?.get_value() || [];
        const scope_types = this.data.doctypes.filter(dt =>
            (!selected_types.length || selected_types.includes(dt)) &&
            (!modules.length || modules.includes(this.data.doctype_modules?.[dt])));
        // Determine eligibility over the full selected scope before hiding empty
        // columns or inactive rows. Otherwise the default view inflates usage.
        const scope_rows = this.data.rows.filter(row =>
            (!users.length || users.includes(row.user)) &&
            (!departments.length || departments.includes(row.department || "__unassigned__")))
            .map(row => {
                const total = scope_types.reduce((sum, dt) => sum + Number(row.counts[dt] || 0), 0);
                const eligible = Boolean(row.monitored && scope_types.some(dt => (row.can_act || row.can_create || []).includes(dt)));
                return {...row, total, eligible,
                    usage_status: !eligible ? "Historical activity" : total > 0 ? "Using" : "Not Using"};
            }).filter(row => row.eligible || row.total > 0);
        const eligible_users = scope_rows.filter(row => row.eligible).length;
        const using = scope_rows.filter(row => row.eligible && row.total > 0).length;
        const view = this.activity_view?.get_value() || "With Activity";
        const rows = scope_rows.filter(row => view === "All" ||
            (view === "Without Activity" ? row.eligible && row.total === 0 : row.total > 0));
        const scope_counts = Object.fromEntries(scope_types.map(dt => [dt,
            scope_rows.reduce((sum, row) => sum + Number(row.counts[dt] || 0), 0)]));
        const doctypes = scope_types.filter(dt => {
            if (view === "With Activity" && !selected_types.length) return scope_counts[dt] > 0;
            return selected_types.length || scope_counts[dt] > 0 || scope_rows.some(row => row.eligible && (row.can_act || row.can_create || []).includes(dt));
        });
        const counts = Object.fromEntries(doctypes.map(dt => [dt, rows.reduce((sum, row) => sum + Number(row.counts[dt] || 0), 0)]));
        const total = rows.reduce((sum, row) => sum + row.total, 0);
        return {doctypes, rows, totals: {counts, total}, summary: {
            documents: scope_rows.reduce((sum, row) => sum + row.total, 0),
            using, not_using: eligible_users - using, eligible_users,
            usage_rate: eligible_users ? Math.round(using / eligible_users * 1000) / 10 : null,
            active_users: scope_rows.filter(row => row.total > 0).length,
            active_doctypes: Object.values(scope_counts).filter(value => value > 0).length,
            historical_users: scope_rows.filter(row => !row.eligible && row.total > 0).length,
        }, view, scope_users: scope_rows.length, scope_rows, scope_doctypes:scope_types};
    }

    apply_filters() {
        if (!this.data) return;
        const filtered = this.filter_data();
        this.render(filtered);
        this.update_live_badges();
        this.chart_builder?.update(this.chart_scope(filtered));
        this.render_print_report(filtered);
        this.$status.text(!this.data.rows.length ? __("No users to display.") :
            !filtered.rows.length ? (filtered.view === "With Activity" ?
                __("No matching actions were recorded in this scope and date range. Select Without Activity or All to see eligible users.") :
                __("No users match this Activity View. Try All or adjust your filters.")) :
            !filtered.summary.documents ? __("No transactions match the current filters. Zero counts are shown below.") : "");
    }

    async refresh() {
        const date_from = this.date_from.get_value();
        const date_to = this.date_to.get_value();
        const request_key = JSON.stringify([date_from, date_to, this.selected_action_type()]);
        if (this.loading && this.request_key === request_key) return;
        this.request_key = request_key;
        const sequence = ++this.sequence;
        this.data = null;
        this.loading = false;
        this.chart_builder?.clear();
        this.$root.find(".utd-cards-host").empty();
        this.$root.find(".utd-scope-host").empty();
        this.$root.find(".utd-insights-host").empty();
        this.$root.find(".utd-print-report").empty();
        this.$results.empty();
        this.$root.attr("aria-busy", "false");
        if (!date_from || !date_to) {
            this.$status.text(__("Select Date From and Date To."));
            return;
        }
        if (date_from > date_to) {
            this.$status.text(__("Date From must be on or before Date To."));
            return;
        }
        this.$root.attr("aria-busy", "true");
        this.loading = true;
        this.$status.text(__("Loading transaction counts…"));
        try {
            const response = await frappe.call({
                method: "qcmc_logic.qcmc_logics.page.user_transaction_dashboard.user_transaction_dashboard.get_data",
                args: {date_from, date_to, action_type:this.selected_action_type()},
            });
            if (sequence !== this.sequence) return;
            const data = response.message;
            if (!data || !Array.isArray(data.rows)) throw new Error("Missing dashboard data");
            this.data = data;
            this.apply_filters();
        } catch (error) {
            if (sequence !== this.sequence) return;
            this.$results.empty();
            this.$status.text(__("Unable to load transaction counts. Check your connection and access, then select Refresh."));
        } finally {
            if (sequence === this.sequence) {
                this.loading = false;
                this.$root.attr("aria-busy", "false");
            }
        }
    }

    print_report() {
        if (!this.data || this.loading) {
            frappe.msgprint?.(__("Load the dashboard before printing the management report."));
            return;
        }
        this.render_print_report(this.filter_data());
        window.print();
    }

    render_print_report(data) {
        const escape = value => frappe.utils.escape_html(String(value ?? ""));
        const number = value => escape(Number(value || 0).toLocaleString());
        const date_from = this.date_from.get_value();
        const date_to = this.date_to.get_value();
        const eligible = Number(data.summary.using || 0) + Number(data.summary.not_using || 0);
        const by_count = [...(data.scope_rows || data.rows)].filter(row => row.total > 0)
            .sort((a, b) => b.total - a.total || String(a.employee_name).localeCompare(String(b.employee_name)));
        const doc_counts = (data.scope_doctypes || data.doctypes).map(dt => ({
            name: dt, count: (data.scope_rows || data.rows).reduce((sum, row) => sum + Number(row.counts?.[dt] || 0), 0),
        })).filter(entry => entry.count).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
        const top_types = doc_counts.slice(0, 12);
        const top_users = by_count.slice(0, 10);
        // Department grouping is based on the current Employee department
        // associated with each action actor, not a document-level department.
        const department_map = new Map();
        for (const row of (data.scope_rows || data.rows)) {
            const name = row.department || __("Unassigned");
            const current = department_map.get(name) || {name, users: 0, active: 0, documents: 0};
            if (row.eligible) current.users++;
            if (row.eligible && row.total > 0) current.active++;
            current.documents += Number(row.total || 0);
            department_map.set(name, current);
        }
        const department_rows = [...department_map.values()].sort((a, b) =>
            b.documents - a.documents || a.name.localeCompare(b.name));
        const concentration = data.summary.documents && by_count.length
            ? (by_count[0].total / data.summary.documents * 100).toFixed(1) : "0.0";
        const generated_at = frappe.datetime.str_to_user(frappe.datetime.get_today());
        const using = number(data.summary.using);
        const not_using = number(data.summary.not_using);
        const rate = data.summary.usage_rate == null ? "N/A" : `${number(data.summary.usage_rate)}%`;
        const tables = (items, label, make_name) => items.length ? items.map((item, i) =>
            `<tr><td class="utd-print-rank">${i + 1}</td><td>${escape(make_name(item))}</td><td class="utd-print-numeric">${number(item.count ?? item.total)}</td></tr>`).join("") :
            `<tr><td colspan="3">${escape(__("No recorded activity in this period."))}</td></tr>`;
        const selected = [
            ["Action Type", [this.action_type?.get_value() || "All actions"]],
            ["Modules", this.modules?.get_value() || []],
            ["DocTypes", this.doctypes?.get_value() || []],
            ["Users", this.users?.get_value() || []],
            ["Department", this.departments?.get_value() || []],
        ].filter(([, values]) => values.length).map(([name, values]) => `${name}: ${values.join(", ")}`);
        const view = this.activity_view?.get_value() || "With Activity";
        const full_matrix = data.doctypes.length <= 6;
        const matrix = full_matrix && data.rows.length ? `<table class="utd-print-matrix"><thead><tr><th>${escape(__("Employee / User"))}</th>${data.doctypes.map(dt => `<th>${escape(dt)}</th>`).join("")}<th>${escape(__("Total"))}</th></tr></thead><tbody>${data.rows.map(row =>
            `<tr><td>${escape(row.employee_name)}<small>${escape(row.user)} · ${escape(row.department || __("Unassigned"))}</small></td>${data.doctypes.map(dt => `<td class="utd-print-numeric">${number(row.counts?.[dt])}</td>`).join("")}<td class="utd-print-numeric">${number(row.total)}</td></tr>`).join("")}</tbody></table>` :
            `<p class="utd-print-note">${escape(__("Detailed transaction matrix is available on screen and through Export displayed table (CSV). Select up to six DocTypes to include a detailed matrix in the printout."))}</p>`;
        const department_table = department_rows.length ? department_rows.map(row =>
            `<tr><td>${escape(row.name)}</td><td class="utd-print-numeric">${number(row.users)}</td><td class="utd-print-numeric">${number(row.active)}</td><td class="utd-print-numeric">${number(row.documents)}</td></tr>`
        ).join("") : `<tr><td colspan="4">${escape(__("No department records match this selection."))}</td></tr>`;
        const findings = [
            eligible
                ? `${data.summary.using} of ${eligible} currently eligible users recorded at least one selected action (${rate} adoption).`
                : "No users have current action eligibility in the selected scope.",
            by_count.length
                ? `${by_count[0].employee_name} has the largest action count: ${Number(by_count[0].total).toLocaleString()} actions (${concentration}% of selected total).`
                : "No matching activity is recorded for this period.",
            department_rows.length
                ? `Highest recorded department: ${department_rows[0].name}, with ${Number(department_rows[0].documents).toLocaleString()} recorded actions.`
                : "Department breakdown is not available for this selection."
        ];
        const meeting_points = [
            __("Confirm whether ERPNext adoption is expected across all eligible roles; Current permissions do not establish a usage requirement."),
            __("Review workflows with low recorded action counts and verify whether staff use other accounts or channels."),
            __("Assign process owners and agree on appropriate follow-up measurements for the next reporting period.")
        ];
        const html = `<header class="utd-print-header">
                <div><p class="utd-print-kicker">QCMC / MANAGEMENT INFORMATION</p>
                    <h1>ERP Transaction Activity &amp; Adoption</h1>
                    <p>Management meeting report · Internal operational monitoring</p></div>
                <div class="utd-print-document-id"><strong>MANAGEMENT REPORT</strong><span>Prepared: ${escape(generated_at)}</span><span>Internal · Confidential</span></div>
            </header>
            <div class="utd-print-meta">
                <div><strong>Reporting period</strong><span>${escape(date_from)} — ${escape(date_to)}</span></div>
                <div><strong>Employee scope</strong><span>${number(eligible)} eligible users</span></div>
                <div><strong>Transaction scope</strong><span>${number((data.scope_doctypes || data.doctypes).length)} DocTypes</span></div>
                <div><strong>Activity view</strong><span>${escape(view)}</span></div>
            </div>
            ${selected.length ? `<p class="utd-print-selection"><strong>Applied filters:</strong> ${escape(selected.join(" · "))}</p>` : ""}
            <section class="utd-print-executive">
                <h2>01 / Executive summary</h2>
                <p>This report summarizes selected recorded ERPNext actions during the period, attributed to the recorded actor and their current Employee department. It indicates system usage; it does not assess work quality or individual performance.</p>
                <div class="utd-print-kpis">
                    <div><strong>${number(data.summary.documents)}</strong><span>Recorded actions</span></div>
                    <div><strong>${using}</strong><span>Eligible users with activity</span></div>
                    <div><strong>${not_using}</strong><span>Eligible users without activity</span></div>
                    <div><strong>${rate}</strong><span>Usage rate</span></div>
                </div>
                <h3>Key findings</h3>
                <ol class="utd-print-findings">${findings.map(point => `<li>${escape(point)}</li>`).join("")}</ol>
            </section>
            <section class="utd-print-management">
                <h2>02 / Management discussion points</h2>
                <ul>${meeting_points.map(point => `<li>${escape(point)}</li>`).join("")}</ul>
                <p class="utd-print-disclaimer">Suggested discussion items are prompts for management review, not conclusions about staff performance.</p>
            </section>
            <section class="utd-print-departments">
                <h2>03 / Department activity summary</h2>
                <p class="utd-print-subnote">Department reflects current Employee assignment of the recorded actor; historical department transfers are not reconstructed.</p>
                <table><thead><tr><th>Department</th><th class="utd-print-numeric">Eligible users</th><th class="utd-print-numeric">Active users</th><th class="utd-print-numeric">Actions</th></tr></thead>
                    <tbody>${department_table}</tbody></table>
            </section>
            <div class="utd-print-two-col">
                <section><h2>04 / Top transaction types</h2>
                    <table><thead><tr><th>#</th><th>DocType</th><th class="utd-print-numeric">Actions</th></tr></thead>
                    <tbody>${tables(top_types, "doctype", item => item.name)}</tbody></table>
                </section>
                <section><h2>05 / Highest-volume users by recorded action</h2>
                    <table><thead><tr><th>#</th><th>Employee / User</th><th class="utd-print-numeric">Actions</th></tr></thead>
                    <tbody>${tables(top_users, "employee", item => item.employee_name)}</tbody></table>
                </section>
            </div>
            <section class="utd-print-detail"><h2>06 / Detailed transaction breakdown</h2>${matrix}</section>
            <section class="utd-print-actions">
                <h2>07 / Meeting follow-up</h2>
                <table><thead><tr><th>Agreed action / decision</th><th>Owner</th><th>Target date</th></tr></thead>
                    <tbody><tr><td>&nbsp;</td><td></td><td></td></tr><tr><td>&nbsp;</td><td></td><td></td></tr><tr><td>&nbsp;</td><td></td><td></td></tr></tbody></table>
            </section>
            <footer class="utd-print-footer">
                <strong>Methodology and limitations.</strong>
                Counts use creation dates and owners, native Version dates and owners, and Workflow comment dates and owners. A workflow transition can also generate a Version action. Counts are audit events, not unique documents. Unlogged events cannot be recovered. Eligibility reflects current relevant DocType permissions, not historical access or workflow-specific eligibility. Users without a linked Employee department appear as Unassigned. Summary KPIs reflect the full filtered scope; Activity View changes the detailed table only.
                <div>QCMC ERPNext · Internal management report · Confidential</div>
            </footer>`;
        this.$root.find(".utd-print-report").html(html);
    }

    export_csv() {
        if (!this.data) return;
        const data = this.filter_data();
        // Escape spreadsheet formulas as well as CSV quoting so user names
        // and DocType labels cannot be executed in Excel or other viewers.
        const cell = value => {
            let text = String(value ?? "");
            if (/^[\\s\\u0000-\\u001f]*[=+@-]/.test(text)) text = "'" + text;
            return '"' + text.replace(/"/g, '""') + '"';
        };
        const columns = ["Employee / User", "User ID", "Department", "Usage Status", ...data.doctypes, "Total"];
        const records = data.rows.map(row => [row.employee_name, row.user, row.department || __("Unassigned"), row.usage_status,
            ...data.doctypes.map(dt => (row.monitored && (row.can_act || row.can_create || []).includes(dt)) || row.counts[dt] ? Number(row.counts[dt] || 0) : ""), row.total]);
        records.push(["Total", "", "", "", ...data.doctypes.map(dt => data.totals.counts[dt]), data.totals.total]);
        const csv = "\uFEFF" + [columns, ...records].map(row => row.map(cell).join(",")).join("\r\n");
        const blob = new Blob([csv], {type: "text/csv;charset=utf-8"});
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `transaction-management-${this.selected_action_type()}-${this.date_from.get_value()}-to-${this.date_to.get_value()}.csv`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    }

    render(data) {
        const escape = value => frappe.utils.escape_html(String(value ?? ""));
        const number = value => escape(Number(value || 0).toLocaleString());
        const cards = [
            [__("Using"), number(data.summary.using), "using"],
            [__("Not Using"), number(data.summary.not_using), "not-using"],
            [__("Usage Rate"), data.summary.usage_rate == null ? "—" : `${number(data.summary.usage_rate)}%`, "rate"],
            [__("Total Recorded Actions"), number(data.summary.documents), "transactions"],
        ].map(([label, value, kind]) => `
            <div class="utd-card utd-card-${kind}">
                <div class="utd-card-label text-muted">${escape(label)}</div>
                <div class="utd-card-value">${value}</div>
            </div>
        `).join("");
        const eligible = Number(data.summary.using || 0) + Number(data.summary.not_using || 0);
        const activity = [...data.scope_rows || data.rows].filter(row => row.total > 0)
            .sort((a, b) => b.total - a.total || String(a.employee_name).localeCompare(String(b.employee_name)));
        const leader = activity[0];
        const share = leader && data.summary.documents ? (leader.total / data.summary.documents * 100).toFixed(1) : null;
        const adoption = data.summary.usage_rate == null ? "No eligible users in the selected scope." :
            `${data.summary.using} of ${eligible} eligible users recorded at least one selected action (${data.summary.usage_rate}% adoption).`;
        const activityNote = leader ? `${leader.employee_name} has the highest recorded action volume (${leader.total.toLocaleString()} actions, ${share}% of this scope).` :
            "No matching actions were recorded in the selected period.";
        this.$root.find(".utd-scope-host").html(`<div class="utd-report-meta"><span><strong>${escape(__("Reporting period"))}</strong> ${escape(this.date_from.get_value())} — ${escape(this.date_to.get_value())}</span><span><strong>${escape(__("Coverage"))}</strong> ${number(data.scope_doctypes?.length ?? data.doctypes.length)} ${escape(__("transaction types"))} · ${number(eligible)} ${escape(__("eligible users"))}</span></div>`);
        this.$root.find(".utd-insights-host").html(`<section class="utd-executive-brief" aria-label="${escape(__("Executive observations"))}"><div class="utd-section-kicker">EXECUTIVE SNAPSHOT</div><h3>${escape(__("Key observations"))}</h3><div class="utd-insights-grid"><p>${escape(adoption)}</p><p>${escape(activityNote)}</p></div><small>${escape(__("Counts are recorded events, not unique documents. Workflow events may coincide with edits or submissions. Eligibility reflects current relevant permissions, not historical access."))}</small></section>`);
        let table = "";
        if (data.rows.length || this.data?.rows.length) {
            const headers = data.doctypes.map(dt => `<th scope="col" class="utd-number">${escape(__(dt))}</th>`).join("");
            const rows = data.rows.map(row => `
                <tr>
                    <th scope="row" class="utd-name">
                        <div>${escape(row.employee_name)}</div>
                        <div class="utd-live-row text-muted" data-utd-live-user="${escape(row.user)}">—</div>
                        <div class="utd-user text-muted">${escape(row.user)} · ${escape(row.department || __("Unassigned"))}</div>
                        <span class="utd-usage-status ${row.eligible ? (row.total > 0 ? "utd-using" : "utd-not-using") : "text-muted"}">${escape(__(row.usage_status || ""))}</span>
                    </th>
                    ${data.doctypes.map(dt => {
                        const count = Number(row.counts[dt] || 0);
                        const allowed = row.monitored && (row.can_act || row.can_create || []).includes(dt);
                        const title = !allowed ? (count > 0 ?
                            __("Historical count; no current relevant permission") : __("No current relevant permission")) :
                            count ? __("Actions recorded in the selected period") : __("Has relevant permission; no recorded actions");
                        return `<td class="utd-number${count ? "" : " text-muted"}" title="${escape(title)}">${count || allowed ? number(count) : "—"}</td>`;
                    }).join("")}
                    <td class="utd-number utd-total">${number(row.total)}</td>
                </tr>
            `).join("") || `<tr><td colspan="${data.doctypes.length + 2}" class="text-muted">${escape(__("No users match the current filters."))}</td></tr>`;
            const footer = `<tr><th scope="row" class="utd-name">${escape(__("Total"))}</th>
                ${data.doctypes.map(dt => `<td class="utd-number">${number(data.totals.counts[dt])}</td>`).join("")}
                <td class="utd-number utd-total">${number(data.totals.total)}</td></tr>`;
            table = `
                <div class="utd-table-scroll" tabindex="0" role="region" aria-label="${escape(__("Transaction counts by user and DocType"))}">
                    <table class="table table-bordered utd-table">
                        <caption class="sr-only">${escape(__("Recorded actions by user and DocType in the selected date range"))}</caption>
                        <thead><tr><th scope="col" class="utd-name">${escape(__("Employee / User"))}</th>${headers}<th scope="col" class="utd-number utd-total">${escape(__("Total"))}</th></tr>
                        </thead>
                        <tbody>${rows}</tbody>
                        <tfoot>${footer}</tfoot>
                    </table>
                </div>
            `;
        }
        this.$root.find(".utd-cards-host").html(`<div class="utd-cards">${cards}</div>`);
        this.$results.html(`<div class="utd-section-heading"><div><div class="utd-section-kicker">DETAILED BREAKDOWN</div><h3>${escape(__("Employee transaction matrix"))}</h3></div><span>${number(data.rows.length)} ${escape(__("displayed users"))}</span></div><p class="utd-legend text-muted small">${escape(__("Using / Not Using: enabled System Users with current relevant access in the selected scope. Cards include both groups regardless of Activity View."))}
                <br>${escape(__("0 = has relevant access, no recorded activity; — = no current relevant access. Historical counts are retained. Table totals follow the displayed rows."))}</p>${table}`);
    }

    add_styles() {
        if (document.getElementById("user-transaction-dashboard-style")) return;
        const style = document.createElement("style");
        style.id = "user-transaction-dashboard-style";
        style.textContent = `
            /* Desk has one viewport scroller. Nested fixed-height page wrappers
               otherwise leave a second scrollbar and a viewport of empty space. */
            @media screen {
                html:has(> body[data-route="user-transaction-dashboard"]) {
                    height:100%; max-height:100%; overflow:hidden !important;
                }
                body[data-route="user-transaction-dashboard"] {
                    height:100vh; height:100dvh; min-height:0; max-height:100dvh;
                    margin:0; overflow:hidden !important;
                }
                body[data-route="user-transaction-dashboard"] > .main-section {
                    box-sizing:border-box; flex:1 1 auto; min-width:0; min-height:0;
                    height:100%; max-height:100%; overflow-x:hidden; overflow-y:auto;
                    overscroll-behavior-y:contain; scrollbar-gutter:auto;
                }
                body[data-route="user-transaction-dashboard"] > .main-section > #body,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .page-wrapper,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .page-body,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .page-content,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .layout-main,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .layout-main-section-wrapper,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .layout-main-section {
                    height:auto !important; min-height:0 !important; max-height:none !important;
                    overflow:visible !important; min-width:0;
                }
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .page-head {
                    position:sticky; top:0; z-index:6;
                }
            }
            .user-transaction-dashboard { box-sizing: border-box; width: 100%; min-width: 0; padding: 16px clamp(16px, 2.5vw, 36px) 48px; --utd-ink: #17324d; --utd-accent: #245b93; }
            .user-transaction-dashboard .utd-workspace-bar {display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:0 0 14px;}
            .user-transaction-dashboard .utd-section-nav,.user-transaction-dashboard .utd-report-tools,.user-transaction-dashboard .utd-quick-dates {display:flex;align-items:center;gap:7px;flex-wrap:wrap;}
            .user-transaction-dashboard .utd-workspace-bar .btn,.user-transaction-dashboard .utd-quick-dates .btn {border-radius:7px;font-weight:600;}
            .user-transaction-dashboard .utd-filter-shell {border:1px solid var(--border-color,#dce3ea);border-radius:12px;background:var(--card-bg,#fff);padding:15px 17px;margin-bottom:16px;}
            .user-transaction-dashboard .utd-filter-heading {display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:8px;}
            .user-transaction-dashboard .utd-filter-heading strong {font-size:13px;}
            .user-transaction-dashboard .utd-period-active {background:var(--subtle-fg,#eaf1f8);border-color:var(--primary,#245b93);color:var(--text-color);}
            .user-transaction-dashboard .utd-filters {margin-bottom:0;}
            .user-transaction-dashboard .utd-cards-host,.user-transaction-dashboard .utd-chart-host,.user-transaction-dashboard .utd-results {scroll-margin-top:75px;}
            @media (max-width: 767px) {.user-transaction-dashboard .utd-workspace-bar > div {width:100%;}.user-transaction-dashboard .utd-workspace-bar .btn {flex:1;}.user-transaction-dashboard .utd-filter-shell {padding:12px;}.user-transaction-dashboard .utd-filter-heading {align-items:flex-start;}.user-transaction-dashboard .utd-quick-dates .btn {flex:1;}}
            .user-transaction-dashboard .utd-report-heading { display:flex; align-items:center; justify-content:space-between; gap:20px; padding:26px 30px; margin-bottom:20px; border-radius:14px; background:linear-gradient(115deg,#102f4d,#245b93); color:#fff; }
            .user-transaction-dashboard .utd-report-heading h2 {font-size:25px;line-height:1.25;font-weight:700;margin:8px 0;color:#fff;}
            .user-transaction-dashboard .utd-report-heading p {margin:0;color:#dbe8f4;max-width:690px;font-size:13px;}
            .user-transaction-dashboard .utd-eyebrow,.user-transaction-dashboard .utd-section-kicker {font-size:10px;letter-spacing:1.5px;font-weight:750;}
            .user-transaction-dashboard .utd-eyebrow {color:#afd5f5;}
            .user-transaction-dashboard .utd-report-tag {font-size:10px;letter-spacing:1px;font-weight:700;color:#dceaf9;border:1px solid #7199bc;padding:9px 12px;border-radius:99px;white-space:nowrap;}
            .user-transaction-dashboard .utd-report-meta {display:flex;flex-wrap:wrap;gap:12px 28px;padding:12px 18px;margin-bottom:16px;background:var(--subtle-fg,#f3f6fa);border-radius:9px;font-size:12px;}
            .user-transaction-dashboard .utd-report-meta strong {margin-right:8px;color:var(--utd-ink);}
            .user-transaction-dashboard .utd-executive-brief {padding:22px 24px;margin:0 0 24px;border:1px solid var(--border-color,#dce3ea);border-radius:12px;background:var(--card-bg,#fff);}
            .user-transaction-dashboard .utd-section-kicker {color:var(--utd-accent);margin-bottom:5px;}
            .user-transaction-dashboard .utd-executive-brief h3,.user-transaction-dashboard .utd-section-heading h3 {margin:0;font-size:17px;font-weight:700;}
            .user-transaction-dashboard .utd-insights-grid {display:grid;grid-template-columns:1fr 1fr;gap:18px;margin:14px 0 12px;}
            .user-transaction-dashboard .utd-insights-grid p {margin:0;padding:13px 16px;background:var(--subtle-fg,#f3f6fa);border-radius:8px;font-size:13px;line-height:1.6;}
            .user-transaction-dashboard .utd-executive-brief small {font-size:11px;color:var(--text-muted,#75808c);}
            .user-transaction-dashboard .utd-section-heading {display:flex;align-items:end;justify-content:space-between;gap:12px;margin:26px 0 12px;}
            .user-transaction-dashboard .utd-section-heading span {font-size:12px;color:var(--text-muted,#75808c);}
            .user-transaction-dashboard .utd-table tbody tr:hover td,.user-transaction-dashboard .utd-table tbody tr:hover th {background:var(--subtle-fg,#f3f6fa);}
            .user-transaction-dashboard .utd-table thead th {color:var(--utd-ink);font-size:12px;font-weight:700;}
            .user-transaction-dashboard .utd-card {box-shadow:0 3px 12px rgba(20,44,67,.04);}
            @media (max-width: 767px) {.user-transaction-dashboard .utd-report-heading{padding:20px;align-items:flex-start;flex-direction:column}.user-transaction-dashboard .utd-insights-grid{grid-template-columns:1fr}.user-transaction-dashboard .utd-report-tag{white-space:normal}}
            @media print {body[data-route="user-transaction-dashboard"]{height:auto;overflow:visible}.user-transaction-dashboard .utd-report-heading{-webkit-print-color-adjust:exact;print-color-adjust:exact}.user-transaction-dashboard .utd-table-scroll{max-height:none;overflow:visible}.user-transaction-dashboard .utd-filters{display:none}}
            .user-transaction-dashboard .utd-print-report { display: none; }
            @page { size: A4 landscape; margin: 13mm 13mm 15mm; }
            @media print {
                html, body, body[data-route="user-transaction-dashboard"], body[data-route="user-transaction-dashboard"] > .main-section {
                    width: 100% !important; height: auto !important; min-height: 0 !important;
                    overflow: visible !important; background: #fff !important;
                }
                body[data-route="user-transaction-dashboard"] .navbar,
                body[data-route="user-transaction-dashboard"] .page-head,
                body[data-route="user-transaction-dashboard"] .layout-side-section,
                body[data-route="user-transaction-dashboard"] .desk-sidebar,
                body[data-route="user-transaction-dashboard"] .sidebar-column,
                body[data-route="user-transaction-dashboard"] .page-footer,
                body[data-route="user-transaction-dashboard"] .footer-powered,
                body[data-route="user-transaction-dashboard"] .page-actions,
                body[data-route="user-transaction-dashboard"] .standard-actions { display: none !important; }
                body[data-route="user-transaction-dashboard"] .layout-main,
                body[data-route="user-transaction-dashboard"] .layout-main-section,
                body[data-route="user-transaction-dashboard"] .page-content,
                body[data-route="user-transaction-dashboard"] .page-body,
                body[data-route="user-transaction-dashboard"] .page-container,
                body[data-route="user-transaction-dashboard"] .page-wrapper,
                body[data-route="user-transaction-dashboard"] .main-section { width:100% !important; max-width:none !important; margin:0 !important; padding:0 !important; border:0 !important; box-shadow:none !important; }
                .user-transaction-dashboard { padding:0 !important; margin:0 !important; width:100% !important; color:#182d40 !important; font-family:Arial,Helvetica,sans-serif !important; }
                .user-transaction-dashboard > :not(.utd-print-report) { display:none !important; }
                .user-transaction-dashboard .utd-print-report { display:block !important; font-size:9pt; line-height:1.45; color:#182d40; }
                .utd-print-report .utd-print-header { display:flex; justify-content:space-between; align-items:flex-start; gap:20mm; border-bottom:2px solid #183d60; padding:0 0 12px; margin-bottom:14px; }
                .utd-print-report .utd-print-kicker {font-size:8pt;color:#426a8c;letter-spacing:1.5px;font-weight:700;margin:0 0 5px;}
                .utd-print-report h1 {font-size:20pt;line-height:1.2;color:#173b5e;margin:0 0 6px;font-weight:700;}
                .utd-print-report .utd-print-header p:last-child {margin:0;color:#546779;font-size:9pt;}
                .utd-print-report .utd-print-header > span {border:1px solid #a6b6c7;padding:6px 9px;border-radius:4px;font-size:7pt;letter-spacing:0.7px;white-space:nowrap;}
                .utd-print-report .utd-print-meta {display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:8px;}
                .utd-print-report .utd-print-meta > div {background:#edf3f7;padding:10px;break-inside:avoid;}
                .utd-print-report .utd-print-meta strong {display:block;font-size:7pt;text-transform:uppercase;letter-spacing:.6px;color:#53687b;}
                .utd-print-report .utd-print-meta span {display:block;font-size:10pt;font-weight:700;margin-top:3px;}
                .utd-print-report .utd-print-selection {font-size:7.5pt;color:#53687b;overflow-wrap:anywhere;padding:6px 0;margin:0 0 8px;}
                .utd-print-report h2 {font-size:11pt;color:#173b5e;font-weight:700;margin:15px 0 8px;padding-bottom:5px;border-bottom:1px solid #b9c9d8;}
                .utd-print-report .utd-print-kpis {display:grid;grid-template-columns:repeat(4,1fr);gap:9px;}
                .utd-print-report .utd-print-kpis > div {border:1px solid #cbd6e1;border-top:3px solid #245b93;padding:10px 12px;break-inside:avoid;}
                .utd-print-report .utd-print-kpis strong {font-size:17pt;line-height:1.2;display:block;color:#173b5e;}
                .utd-print-report .utd-print-kpis span {font-size:8pt;color:#52677a;display:block;margin-top:4px;}
                .utd-print-report .utd-print-analysis {margin:10px 0 14px;padding:10px 12px;border-left:3px solid #245b93;background:#f4f7fa;break-inside:avoid;}
                .utd-print-report .utd-print-two-col {display:grid;grid-template-columns:1fr 1fr;gap:14mm;align-items:start;}
                .utd-print-report section {min-width:0;}
                .utd-print-report table {width:100%;border-collapse:collapse;table-layout:fixed;margin:0 0 12px;font-size:8pt;}
                .utd-print-report th {text-align:left;background:#e9f0f6;color:#183b59;font-weight:700;}
                .utd-print-report td,.utd-print-report th {padding:5px 7px;border-bottom:1px solid #d5dfe8;overflow-wrap:anywhere;vertical-align:top;}
                .utd-print-report tbody tr:nth-child(even) td {background:#f8fafc;}
                .utd-print-report thead {display:table-header-group;}
                .utd-print-report tr {break-inside:avoid;page-break-inside:avoid;}
                .utd-print-report .utd-print-rank {width:26px;color:#60758a;}
                .utd-print-report .utd-print-numeric {text-align:right;font-variant-numeric:tabular-nums;width:70px;}
                .utd-print-report .utd-print-detail {break-before:auto;page-break-before:auto;}
                .utd-print-report .utd-print-matrix th,.utd-print-report .utd-print-matrix td {font-size:7pt;padding:5px 6px;}
                .utd-print-report .utd-print-matrix small {display:block;color:#667788;font-size:6.5pt;}
                .utd-print-report .utd-print-note {border:1px dashed #b9c9d8;padding:10px;color:#546779;}
                .utd-print-report .utd-print-footer {border-top:1px solid #b9c9d8;margin-top:14px;padding-top:8px;font-size:7pt;line-height:1.5;color:#506276;break-inside:avoid;}
                .utd-print-report .utd-print-footer div {margin-top:5px;font-weight:700;}
                .utd-print-report .utd-print-two-col,.utd-print-report .utd-print-kpis,.utd-print-report .utd-print-header {-webkit-print-color-adjust:exact;print-color-adjust:exact;}
                .utd-print-report .utd-print-document-id {display:flex;flex-direction:column;gap:4px;min-width:37mm;text-align:right;color:#52677a;font-size:8pt;}
                .utd-print-report .utd-print-document-id strong {font-size:8pt;letter-spacing:1px;color:#173b5e;}
                .utd-print-report .utd-print-executive > p {font-size:9pt;line-height:1.55;color:#405367;margin:6px 0 12px;}
                .utd-print-report h3 {font-size:9pt;font-weight:700;color:#173b5e;margin:10px 0 5px;}
                .utd-print-report .utd-print-findings {margin:0 0 10px;padding-left:20px;line-height:1.55;}
                .utd-print-report .utd-print-findings li {padding:2px 0;}
                .utd-print-report .utd-print-management {border:1px solid #d1deea;background:#f7fafc;padding:9px 13px;break-inside:avoid;}
                .utd-print-report .utd-print-management h2 {margin-top:2px;}
                .utd-print-report .utd-print-management ul {margin:6px 0 6px;padding-left:18px;line-height:1.5;}
                .utd-print-report .utd-print-management li {margin:3px 0;}
                .utd-print-report .utd-print-disclaimer,.utd-print-report .utd-print-subnote {font-size:7.5pt;color:#637386;margin:4px 0 7px;}
                .utd-print-report .utd-print-actions {break-inside:avoid;}
                .utd-print-report .utd-print-actions td {height:21px;}
                .utd-print-report .utd-print-actions th:nth-child(1) {width:65%;}
                .utd-print-report .utd-print-actions th:nth-child(2) {width:20%;}
                .utd-print-report .utd-print-actions th:nth-child(3) {width:15%;}
                .utd-print-report section {break-inside:auto;}
                .utd-print-report h2 {break-after:avoid;page-break-after:avoid;}
                .utd-print-report .utd-print-meta,.utd-print-report .utd-print-executive,.utd-print-report .utd-print-management {break-inside:avoid;}
                .utd-print-report .utd-print-departments table td:first-child {font-weight:600;}
                .utd-print-report .utd-print-two-col {break-inside:auto;}
                .utd-print-report .utd-print-footer {font-size:7.5pt;}

            }
            .user-transaction-dashboard .utd-filters { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; padding: 16px; margin-bottom: 16px; border: 1px solid var(--border-color, #d1d8dd); border-radius: var(--border-radius-md, 8px); background: var(--card-bg, #fff); }
            .user-transaction-dashboard .utd-filter .frappe-control { margin-bottom: 0; }
            .user-transaction-dashboard .utd-filter .dropdown-menu { min-width: 280px; max-width: 85vw; }
            .user-transaction-dashboard .utd-description { margin-bottom: 16px; }
            .user-transaction-dashboard .utd-status:empty { display: none; }
            .user-transaction-dashboard .utd-cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px; margin-bottom: 16px; }
            .user-transaction-dashboard .utd-card { background: var(--card-bg, #fff); border: 1px solid var(--border-color, #d1d8dd); border-radius: var(--border-radius-md, 8px); padding: 20px; }
            .user-transaction-dashboard .utd-card-label { font-size: 13px; margin-bottom: 8px; }
            .user-transaction-dashboard .utd-card-value { font-size: 28px; font-weight: 600; color: var(--text-color); }
            .user-transaction-dashboard .utd-card-using { border-top: 3px solid var(--green-500, #28a745); }
            .user-transaction-dashboard .utd-card-not-using { border-top: 3px solid var(--orange-500, #f59e0b); }
            .user-transaction-dashboard .utd-usage-status { display: inline-block; font-size: 11px; font-weight: 500; margin-top: 6px; }
            .user-transaction-dashboard .utd-using { color: var(--green-600, #198754); }
            .user-transaction-dashboard .utd-not-using { color: var(--orange-600, #b86e00); }
            .user-transaction-dashboard .utd-table-scroll { overflow: auto; max-height: 65vh; border: 1px solid var(--border-color, #d1d8dd); border-radius: var(--border-radius-md, 8px); }
            .user-transaction-dashboard .utd-table { margin: 0; border: 0; border-collapse: separate; border-spacing: 0; width: 100%; }
            .user-transaction-dashboard .utd-table th, .user-transaction-dashboard .utd-table td { padding: 12px 16px; border-width: 0 1px 1px 0; vertical-align: middle; background: var(--card-bg, #fff); }
            .user-transaction-dashboard .utd-table thead { position: sticky; top: 0; z-index: 2; }
            .user-transaction-dashboard .utd-table thead th { background: var(--subtle-fg, #f5f7fa); }
            .user-transaction-dashboard .utd-name { position: sticky; left: 0; z-index: 1; min-width: 240px; max-width: 300px; overflow-wrap: anywhere; }
            .user-transaction-dashboard .utd-table thead .utd-name { z-index: 3; }
            .user-transaction-dashboard .utd-user { font-size: 11px; font-weight: 400; margin-top: 4px; }
            .user-transaction-dashboard .utd-number { text-align: right; min-width: 130px; font-variant-numeric: tabular-nums; }
            .user-transaction-dashboard .utd-table thead .utd-number { max-width: 200px; }
            .user-transaction-dashboard .utd-total, .user-transaction-dashboard tfoot th, .user-transaction-dashboard tfoot td { font-weight: 600; background: var(--subtle-fg, #f5f7fa); }
            @media (max-width: 1100px) {
                .user-transaction-dashboard .utd-filters { grid-template-columns: repeat(3, minmax(0, 1fr)); }
            }
            @media (max-width: 767px) {
                .user-transaction-dashboard .utd-filters { grid-template-columns: 1fr; }
                .user-transaction-dashboard .utd-cards { grid-template-columns: 1fr; gap: 10px; }
                .user-transaction-dashboard .utd-card { padding: 14px; }
                .user-transaction-dashboard .utd-name { min-width: 170px; max-width: 200px; }
            }

            .user-transaction-dashboard .utd-live-host { margin: 0 0 20px; }
            .user-transaction-dashboard .utd-live-heading { margin-top: 10px; }
            .user-transaction-dashboard .utd-live-cards { grid-template-columns: repeat(3, minmax(0, 1fr)); margin-bottom: 8px; }
            .user-transaction-dashboard .utd-live-card { display:flex; flex-direction:column; align-items:stretch; gap:6px; min-width:0; width:100%; text-align:left; cursor:pointer; font:inherit; color:var(--text-color); transition:box-shadow .15s ease,border-color .15s ease; }
            .user-transaction-dashboard .utd-live-card:hover { box-shadow:0 5px 16px rgba(20,44,67,.12); border-right-color:var(--primary); border-left-color:var(--primary); border-bottom-color:var(--primary); }
            .user-transaction-dashboard .utd-live-card:focus-visible { outline:2px solid var(--primary,#245b93); outline-offset:3px; }
            .user-transaction-dashboard .utd-live-card-active { border-top:3px solid var(--green-500,#28a745); }
            .user-transaction-dashboard .utd-live-card-signed_in { border-top:3px solid var(--orange-500,#f59e0b); }
            .user-transaction-dashboard .utd-live-card-offline { border-top:3px solid var(--gray-400,#9ca3af); }
            .user-transaction-dashboard .utd-live-card-label { font-size:13px; font-weight:600; }
            .user-transaction-dashboard .utd-live-card-active .utd-live-value { color:var(--green-600,#198754); }
            .user-transaction-dashboard .utd-live-card-signed_in .utd-live-value { color:var(--orange-600,#b86e00); }
            .user-transaction-dashboard .utd-live-card-description { font-size:12px; flex:1; }
            .user-transaction-dashboard .utd-live-card-action { display:flex; align-items:center; justify-content:space-between; gap:8px; margin-top:6px; padding-top:10px; border-top:1px solid var(--border-color); color:var(--text-color); font-weight:600; font-size:12px; }
            .user-transaction-dashboard .utd-live-card-action > span:last-child { font-size:20px; line-height:1; }
            .user-transaction-dashboard .utd-live-note { margin-bottom:0; }
            .utd-live-detail-dialog .utd-live-detail-search { margin-bottom:12px; }
            .utd-live-detail-dialog .utd-live-detail-summary { font-size:12px; margin-bottom:8px; }
            .utd-live-detail-dialog .utd-live-detail-list { max-height:min(55vh,420px); overflow:auto; border:1px solid var(--border-color); border-radius:8px; }
            .utd-live-detail-dialog .utd-live-detail-item { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:12px 14px; border-bottom:1px solid var(--border-color); }
            .utd-live-detail-dialog .utd-live-detail-item:last-child { border-bottom:0; }
            .utd-live-detail-dialog .utd-live-detail-identity { min-width:0; overflow-wrap:anywhere; }
            .utd-live-detail-dialog .utd-live-detail-identity small { display:block; margin-top:3px; }
            .utd-live-detail-dialog .utd-live-empty { padding:16px; margin:0; }
            @media (max-width:767px) { .user-transaction-dashboard .utd-live-cards { grid-template-columns:1fr; } .utd-live-detail-dialog .utd-live-detail-item { flex-wrap:wrap; } }
            @media (prefers-reduced-motion:reduce) { .user-transaction-dashboard .utd-live-card { transition:none; } }

            /* Keep desktop and printed reports unchanged; use the native Desk
               scroller and compact touch layouts on phones. */
            .user-transaction-dashboard .utd-mobile-filter-toggle { display:none; }
            @media screen and (max-width:767px) {
                body[data-route="user-transaction-dashboard"] > .main-section {
                    width:100%; min-width:0; height:100vh; height:100dvh;
                    overflow-x:hidden; overflow-y:auto; scrollbar-gutter:auto;
                    overscroll-behavior-y:contain; scroll-padding-top:var(--page-head-height,48px);
                }
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .page-head { top:0; }
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .layout-main-section-wrapper,
                body[data-route="user-transaction-dashboard"] #page-user-transaction-dashboard .layout-main-section { min-width:0; width:100%; max-width:100%; }
                .user-transaction-dashboard { padding:12px 12px 32px; padding-bottom:calc(32px + env(safe-area-inset-bottom,0px)); }
                .user-transaction-dashboard .utd-report-heading { padding:16px; gap:12px; margin-bottom:12px; border-radius:10px; }
                .user-transaction-dashboard .utd-report-heading > div { min-width:0; max-width:100%; }
                .user-transaction-dashboard .utd-report-heading h2 { font-size:21px; line-height:1.2; margin:6px 0; overflow-wrap:anywhere; }
                .user-transaction-dashboard .utd-report-heading p { font-size:12px; line-height:1.5; }
                .user-transaction-dashboard .utd-eyebrow { font-size:9px; letter-spacing:.8px; line-height:1.4; }
                .user-transaction-dashboard .utd-report-tag { font-size:9px; padding:6px 9px; letter-spacing:.6px; }
                .user-transaction-dashboard .utd-workspace-bar { gap:8px; margin-bottom:12px; }
                .user-transaction-dashboard .utd-section-nav,
                .user-transaction-dashboard .utd-report-tools { display:grid; gap:6px; width:100%; }
                .user-transaction-dashboard .utd-section-nav { grid-template-columns:repeat(3,minmax(0,1fr)); }
                .user-transaction-dashboard .utd-report-tools { grid-template-columns:repeat(2,minmax(0,1fr)); }
                .user-transaction-dashboard .utd-workspace-bar .btn,
                .user-transaction-dashboard .utd-quick-dates .btn { min-width:0; min-height:44px; height:auto; margin:0; white-space:normal; overflow-wrap:normal; padding:6px 4px; font-size:11px; line-height:1.25; }
                .user-transaction-dashboard .utd-filter-shell { padding:10px; margin-bottom:12px; }
                .user-transaction-dashboard .utd-filter-heading { display:block; margin:0; }
                .user-transaction-dashboard .utd-filter-title { display:flex; align-items:center; justify-content:space-between; gap:6px; margin-bottom:8px; }
                .user-transaction-dashboard .utd-mobile-filter-toggle { display:inline-flex; align-items:center; justify-content:center; gap:5px; min-height:44px; white-space:normal; font-size:12px; }
                .user-transaction-dashboard .utd-quick-dates { display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:6px; }
                .user-transaction-dashboard .utd-quick-dates .btn { grid-column:span 2; }
                .user-transaction-dashboard .utd-quick-dates .btn:nth-child(n+4) { grid-column:span 3; }
                .user-transaction-dashboard .utd-filters { display:none; border:0; padding:0; margin:12px 0 0; gap:12px; }
                .user-transaction-dashboard .utd-mobile-filters-open .utd-filters { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); }
                .user-transaction-dashboard .utd-filter { min-width:0; grid-column:1 / -1; }
                .user-transaction-dashboard .utd-filter:nth-child(-n+2) { grid-column:auto; }
                .user-transaction-dashboard .utd-filter .form-control { min-height:40px; min-width:0; }
                .user-transaction-dashboard .utd-filter .dropdown-menu { min-width:0; width:100%; max-width:100%; overflow-wrap:anywhere; }
                .user-transaction-dashboard .utd-description { font-size:11px; line-height:1.45; margin-bottom:10px; }
                .user-transaction-dashboard .utd-section-heading { align-items:flex-start; flex-direction:column; gap:4px; margin:16px 0 10px; }
                .user-transaction-dashboard .utd-cards { grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
                .user-transaction-dashboard .utd-card { min-width:0; padding:12px; }
                .user-transaction-dashboard .utd-card-value { font-size:24px; overflow-wrap:anywhere; }
                .user-transaction-dashboard .utd-card-label { font-size:12px; }
                .user-transaction-dashboard .utd-live-cards { grid-template-columns:1fr; }
                .user-transaction-dashboard .utd-live-card { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:3px 12px; align-items:center; }
                .user-transaction-dashboard .utd-live-card-label { grid-column:1; grid-row:1; }
                .user-transaction-dashboard .utd-live-card-description { grid-column:1; grid-row:2; font-size:11px; }
                .user-transaction-dashboard .utd-live-value { grid-column:2; grid-row:1 / 3; text-align:right; }
                .user-transaction-dashboard .utd-live-card-action { grid-column:1 / -1; margin-top:5px; padding-top:6px; }
                .user-transaction-dashboard .utd-executive-brief { padding:14px; }
                .user-transaction-dashboard .utd-report-meta { gap:8px; padding:10px 12px; }
                .user-transaction-dashboard .utd-chart-grid, .user-transaction-dashboard .utd-chart-card,
                .user-transaction-dashboard .utd-chart-canvas, .user-transaction-dashboard .utd-table-scroll { min-width:0; max-width:100%; }
                .user-transaction-dashboard .utd-table-scroll { max-height:60dvh; overflow:auto; }
                .user-transaction-dashboard .utd-table th, .user-transaction-dashboard .utd-table td { padding:9px; font-size:12px; }
                .user-transaction-dashboard .utd-table .utd-name { min-width:128px; max-width:150px; }
                .user-transaction-dashboard .utd-table .utd-number { min-width:90px; }
                .user-transaction-dashboard .utd-cards-host, .user-transaction-dashboard .utd-chart-host,
                .user-transaction-dashboard .utd-results { scroll-margin-top:8px; }
                .utd-live-detail-dialog .utd-live-detail-list { max-height: min(50dvh,420px); }
            }
            @media screen and (max-width:340px) {
                .user-transaction-dashboard .utd-mobile-filters-open .utd-filter { grid-column:1 / -1; }
                .user-transaction-dashboard .utd-report-heading h2 { font-size:19px; }
            }
        `;
        document.head.appendChild(style);
    }
}
