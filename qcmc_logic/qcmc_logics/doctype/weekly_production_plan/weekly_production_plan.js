frappe.ui.form.on("Weekly Production Plan", {
	setup(frm) {
		frm.set_query("section", () => ({
			filters: { company: frm.doc.company || "" },
		}));
		for (const fieldname of ["second_item", "third_item"]) {
			frm.set_query(fieldname, "machine_schedule", (_doc, cdt, cdn) => ({
				query: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_machine_fg_items",
				filters: { machine: frappe.get_doc(cdt, cdn).machine },
			}));
		}
		for (const tableField of ["item_1_schedule", "item_2_schedule"]) {
			frm.set_query("product_code", tableField, (_doc, cdt, cdn) => ({
				query: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_machine_fg_items",
				filters: { machine: frappe.get_doc(cdt, cdn).machine },
			}));
		}
		frm.set_query("roll_code", "extrusion_item_schedule", (_doc, cdt, cdn) => ({
			query: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_machine_fg_items",
			filters: { machine: frappe.get_doc(cdt, cdn).machine },
		}));
	},

	refresh(frm) {
		set_grid_read_only(frm);
		refresh_all_machine_schedule_totals(frm);
		set_weekly_plan_row_editor_size(frm);
		setup_machine_schedule_editor_launcher(frm);
		sync_production_plan_import_controls(frm);
	},

	async company(frm) {
		await frm.set_value("section", null);
		clear_generated_schedule(frm);
	},

	async start_date(frm) {
		if (frm.doc.start_date && frappe.datetime.str_to_obj(frm.doc.start_date).getDay() !== 1) {
			frappe.msgprint({
				title: __("Invalid Start Date"),
				message: __("Start Date must be a Monday."),
				indicator: "red",
			});
			await frm.set_value("start_date", null);
			return;
		}
		refresh_machine_schedule(frm);
	},

	section(frm) {
		sync_production_plan_import_controls(frm);
		refresh_machine_schedule(frm);
	},
});

function sync_production_plan_import_controls(frm) {
	const importButtonLabel = __("Import Production Plan");
	const clearButtonLabel = __("Clear Imported Items");
	const canImport = frm.doc.docstatus === 0 && !is_extrusion_section(frm.doc.section);
	frm.toggle_display("production_plan_file", false);
	frm.remove_custom_button(importButtonLabel);
	frm.remove_custom_button(clearButtonLabel);
	if (canImport) {
		frm.add_custom_button(importButtonLabel, () => show_production_plan_import_dialog(frm));
		frm.add_custom_button(clearButtonLabel, () => clear_imported_production_items(frm));
	}
}

function clear_imported_production_items(frm) {
	const allFg1Rows = frm.doc.item_1_schedule || [];
	const taggedRows = allFg1Rows.filter((row) => cint(row.imported_from_excel));
	const rowsToClear = taggedRows.length ? taggedRows : allFg1Rows;

	if (!rowsToClear.length) {
		frm.fields_dict.import_results?.$wrapper?.empty();
		frappe.show_alert({ message: __("There are no imported items to clear."), indicator: "blue" });
		return;
	}

	const message = taggedRows.length
		? __("Remove {0} Excel-imported schedule row(s)?", [rowsToClear.length])
		: __("This older plan has no import tags. Remove all {0} existing FG1 row(s)?", [rowsToClear.length]);
	frappe.confirm(message, () => {
		for (const row of rowsToClear) {
			frappe.model.clear_doc(row.doctype, row.name);
		}
		frm.refresh_field("item_1_schedule");
		frm.fields_dict.import_results?.$wrapper?.empty();
		frm.dirty();
		frappe.show_alert({ message: __("Imported schedule rows cleared."), indicator: "green" });
	});
}

frappe.ui.form.on("Weekly Production Plan Detail", {
	form_render(frm, cdt, cdn) {
		const gridRow = frm.fields_dict.machine_schedule?.grid?.grid_rows_by_docname?.[cdn];
		const scheduleRow = frappe.get_doc(cdt, cdn);
		setTimeout(() => {
			gridRow?.hide_form();
			open_expanded_schedule_editor(frm, scheduleRow);
		}, 0);
	},
});

function set_weekly_plan_row_editor_size(frm, cdn) {
	const gridRow = frm.fields_dict.machine_schedule?.grid?.grid_rows_by_docname?.[cdn];
	const formWrapper = gridRow?.grid_form?.wrapper;
	const wrapper = formWrapper?.jquery ? formWrapper[0] : formWrapper;
	const modal = wrapper?.closest?.(".modal") || Array.from(document.querySelectorAll(".modal"))
		.filter((element) => element.offsetParent !== null)
		.reverse()
		.find((element) => element.textContent.includes(__("Editing Row")));
	const visibleDialogs = Array.from(document.querySelectorAll(".modal-dialog")).filter((element) => element.offsetParent !== null);
	const modalDialog = wrapper?.closest?.(".modal-dialog") || modal?.querySelector?.(".modal-dialog") || (modal ? visibleDialogs[visibleDialogs.length - 1] : null);
	if (modalDialog) {
		modal?.classList.add("qcmc-weekly-production-plan-row-modal");
		modalDialog.classList.add("qcmc-weekly-production-plan-row-editor");
	}
	if (document.getElementById("qcmc-weekly-production-plan-row-editor-style")) return;
	const style = document.createElement("style");
	style.id = "qcmc-weekly-production-plan-row-editor-style";
	style.textContent = `
		.qcmc-weekly-production-plan-row-modal {
			position: fixed !important;
			inset: 0 !important;
			width: 100vw !important;
			height: 100vh !important;
			height: 100dvh !important;
			padding: 0 !important;
			overflow: hidden !important;
		}
		.qcmc-weekly-production-plan-row-editor {
			position: absolute !important;
			inset: 0 !important;
			width: 100% !important;
			max-width: none !important;
			height: 100% !important;
			margin: 0 !important;
			padding: 0 !important;
		}
		.qcmc-weekly-production-plan-row-editor .modal-content {
			display: flex;
			flex-direction: column;
			height: 100%;
			max-height: 100%;
			border-radius: 0;
		}
		.qcmc-weekly-production-plan-row-editor .modal-body {
			flex: 1 1 auto;
			min-height: 0;
			overflow: auto;
		}
		.qcmc-weekly-production-plan-row-editor .scheduled-items-editor,
		.qcmc-weekly-production-plan-row-editor .scheduled-items-editor .table-responsive {
			width: 100%;
		}
		.qcmc-machine-schedule-detail { padding: 20px 15px 40px; }
		.qcmc-machine-schedule-heading {
			display: flex;
			align-items: end;
			gap: 12px;
			padding-bottom: 16px;
			margin-bottom: 12px;
			border-bottom: 1px solid var(--border-color);
		}
		.qcmc-machine-schedule-selector { min-width: 180px; }
		.qcmc-machine-schedule-selector label { display: block; margin-bottom: 4px; font-size: 11px; color: var(--text-muted); }
		.qcmc-machine-schedule-selector .form-control { height: 32px; }
		.qcmc-machine-schedule-heading .js-back-production-plan { margin-inline-start: auto; }
		.qcmc-machine-schedule-detail .scheduled-items-editor { min-width: 100%; }
		.qcmc-machine-schedule-detail .table-responsive { width: 100%; }
		.qcmc-scheduled-resizable-table { table-layout: fixed; min-width: 100%; }
		.qcmc-scheduled-resizable-table th,
		.qcmc-scheduled-resizable-table td {
			white-space: normal !important;
			overflow-wrap: anywhere;
			word-break: normal;
		}
		.qcmc-scheduled-resizable-table th { position: relative; }
		.qcmc-scheduled-resizable-table th { padding-inline-end: 13px; }
		.qcmc-scheduled-resizable-table .qcmc-description-column { white-space: nowrap !important; }
		.qcmc-scheduled-column-handle { position: absolute; z-index: 2; inset-block: 0; inset-inline-end: -1px; width: 12px; cursor: col-resize; touch-action: none; }
		.qcmc-scheduled-column-handle::after { content: ""; position: absolute; inset-block: 15%; inset-inline-start: 5px; width: 2px; border-radius: 2px; background: var(--border-color, #c8cdd2); }
		.qcmc-scheduled-column-handle:hover::after, .qcmc-scheduled-column-handle:focus-visible::after { background: var(--primary, #5387ed); }
		.qcmc-scheduled-column-resizing, .qcmc-scheduled-column-resizing * { cursor: col-resize !important; user-select: none !important; }
	`;
	document.head.appendChild(style);
}

const productionItemHandlers = {
	product_code(frm, cdt, cdn) {
		populate_production_item(frm, cdt, cdn);
	},
	machine(frm, cdt, cdn) {
		populate_production_item(frm, cdt, cdn);
	},
	paid_hrs(frm, cdt, cdn) {
		calculate_plan_hours(frm, cdt, cdn);
	},
	vos(frm, cdt, cdn) {
		calculate_plan_hours(frm, cdt, cdn);
	},
	cm_co(frm, cdt, cdn) {
		calculate_plan_hours(frm, cdt, cdn);
	},
	stab(frm, cdt, cdn) {
		calculate_plan_hours(frm, cdt, cdn);
	},
	plan_hrs(frm, cdt, cdn) {
		calculate_daily_volume(frm, cdt, cdn);
	},
	soph(frm, cdt, cdn) {
		calculate_daily_volume(frm, cdt, cdn);
	},
	std_weight_gm(frm, cdt, cdn) {
		calculate_daily_volume(frm, cdt, cdn);
	},
	fg1_product_code(frm, cdt, cdn) {
		calculate_daily_volume(frm, cdt, cdn);
	},
	factor_rate(frm, cdt, cdn) {
		calculate_daily_volume(frm, cdt, cdn);
	},
	f_rate(frm, cdt, cdn) {
		calculate_daily_volume(frm, cdt, cdn);
	},
	cycle_time(frm, cdt, cdn) {
		const row = frappe.get_doc(cdt, cdn);
		if (row.doctype === "Weekly Production Plan Item") update_linked_secondary_rows(frm, row);
	},
};

frappe.ui.form.on("Weekly Production Plan Item", productionItemHandlers);
frappe.ui.form.on("Weekly Production Plan Secondary Item", productionItemHandlers);

frappe.ui.form.on("Weekly Production Plan Extrusion Item", {
	roll_code(frm, cdt, cdn) {
		populate_extrusion_item(frm, cdt, cdn);
	},
	machine(frm, cdt, cdn) {
		populate_extrusion_item(frm, cdt, cdn);
	},
	paid_time: calculate_extrusion_output,
	vos: calculate_extrusion_output,
	change_over: calculate_extrusion_output,
	stabilization: calculate_extrusion_output,
});

function render_possible_sales_orders(frm, cdt, cdn) {
	const row = frappe.get_doc(cdt, cdn);
	const gridRow = frm.fields_dict.machine_schedule?.grid?.grid_rows_by_docname?.[cdn];
	const wrapper = gridRow?.grid_form?.fields_dict?.possible_sales_orders?.$wrapper;
	if (!wrapper) return;

	wrapper.html(scheduled_items_html(frm, row));
	enhance_scheduled_item_tables(wrapper);
	bind_scheduled_item_actions(wrapper, frm, row);
}

const expandedScheduleEditors = new Map();

function open_expanded_schedule_editor(frm, scheduleRow) {
	const existingView = expandedScheduleEditors.get(scheduleRow.name);
	if (existingView) {
		refresh_expanded_schedule_editor(frm, scheduleRow);
		return;
	}

	for (const [rowName, view] of expandedScheduleEditors) {
		view.container.remove();
		expandedScheduleEditors.delete(rowName);
	}
	const formLayout = frm.$wrapper.find(".form-layout").first();
	frm.$wrapper.find(".qcmc-machine-schedule-detail").remove();
	const escape = frappe.utils.escape_html;
	const scheduleRows = frm.doc.machine_schedule || [];
	const machines = [...new Set(scheduleRows.map((row) => row.machine).filter(Boolean))];
	const planDates = [...new Set(scheduleRows.map((row) => row.plan_date).filter(Boolean))].sort();
	const machineOptions = machines.map((machine) =>
		`<option value="${escape(machine)}"${machine === scheduleRow.machine ? " selected" : ""}>${escape(machine)}</option>`,
	).join("");
	const dateOptions = planDates.map((planDate) =>
		`<option value="${escape(planDate)}"${planDate === scheduleRow.plan_date ? " selected" : ""}>${escape(frappe.datetime.str_to_user(planDate))}</option>`,
	).join("");
	const wrapper = $(`
		<div class="qcmc-machine-schedule-detail">
			<div class="qcmc-machine-schedule-heading">
				<div class="qcmc-machine-schedule-selector">
					<label>${__("Machine")}</label>
					<select class="form-control input-sm js-schedule-machine">${machineOptions}</select>
				</div>
				<div class="qcmc-machine-schedule-selector">
					<label>${__("Plan Date")}</label>
					<select class="form-control input-sm js-schedule-plan-date">${dateOptions}</select>
				</div>
				<button type="button" class="btn btn-default js-back-production-plan">
					${__("Back to Production Plan")}
				</button>
			</div>
			<div class="qcmc-machine-schedule-content"></div>
		</div>
	`);
	formLayout.hide().after(wrapper);
	frm.$wrapper.addClass("qcmc-machine-schedule-detail-mode");
	const switchSchedule = () => {
		const machine = wrapper.find(".js-schedule-machine").val();
		const planDate = wrapper.find(".js-schedule-plan-date").val();
		const targetRow = scheduleRows.find((row) => row.machine === machine && row.plan_date === planDate);
		if (targetRow) {
			open_expanded_schedule_editor(frm, targetRow);
			return;
		}
		frappe.show_alert({
			message: __("No schedule is available for {0} on {1}.", [machine, frappe.datetime.str_to_user(planDate)]),
			indicator: "orange",
		});
		wrapper.find(".js-schedule-machine").val(scheduleRow.machine);
		wrapper.find(".js-schedule-plan-date").val(scheduleRow.plan_date);
	};
	wrapper.find(".js-schedule-machine, .js-schedule-plan-date").on("change", switchSchedule);
	wrapper.find(".js-back-production-plan").on("click", () => close_machine_schedule_detail(frm));
	expandedScheduleEditors.set(scheduleRow.name, {
		wrapper: wrapper.find(".qcmc-machine-schedule-content"),
		container: wrapper,
		formLayout,
	});
	frm.page.remove_inner_button(__("Back to Production Plan"));
	frm.page.add_inner_button(__("Back to Production Plan"), () => close_machine_schedule_detail(frm));
	refresh_expanded_schedule_editor(frm, scheduleRow);
}

function refresh_expanded_schedule_editor(frm, scheduleRow) {
	const view = expandedScheduleEditors.get(scheduleRow.name);
	const wrapper = view?.wrapper;
	if (!wrapper) return;
	wrapper.html(scheduled_items_html(frm, scheduleRow, true));
	enhance_scheduled_item_tables(wrapper);
	bind_scheduled_item_actions(wrapper, frm, scheduleRow);
}

function close_machine_schedule_detail(frm) {
	for (const [rowName, view] of expandedScheduleEditors) {
		view.container.remove();
		view.formLayout.show();
		expandedScheduleEditors.delete(rowName);
	}
	// Remove stale containers created before machine/date switching cleanup was fixed.
	frm.$wrapper.find(".qcmc-machine-schedule-detail").remove();
	frm.$wrapper.find(".form-layout").first().show();
	frm.$wrapper.removeClass("qcmc-machine-schedule-detail-mode");
	frm.page.remove_inner_button(__("Back to Production Plan"));
}

function enhance_scheduled_item_tables(wrapper) {
	const root = wrapper?.[0] || wrapper;
	if (!root?.querySelectorAll) return;
	root.querySelectorAll("table[data-resize-key]").forEach((table) => {
		const headers = Array.from(table.querySelectorAll("thead th"));
		if (!headers.length) return;
		let colgroup = table.querySelector("colgroup");
		if (!colgroup) {
			colgroup = document.createElement("colgroup");
			headers.forEach(() => colgroup.appendChild(document.createElement("col")));
			table.insertBefore(colgroup, table.firstChild);
		}
		const cols = Array.from(colgroup.children);
		if (cols.length !== headers.length) return;
		const key = `qcmc-weekly-plan-columns-v2:${frappe.session.user}:${table.dataset.resizeKey}`;
		let widths = {};
		try { widths = JSON.parse(localStorage.getItem(key) || "{}"); } catch (error) { /* Ignore unavailable browser storage. */ }
		headers.forEach((header, index) => {
			const headerLabel = header.textContent.trim();
			const isDescription = ["Proddesc", "Rolldesc"].includes(headerLabel);
			if (isDescription) {
				header.classList.add("qcmc-description-column");
				table.querySelectorAll(`tbody tr`).forEach((row) => row.cells[index]?.classList.add("qcmc-description-column"));
			}
			const cells = [header, ...Array.from(table.querySelectorAll("tbody tr"), (row) => row.cells[index]).filter(Boolean)];
			const naturalWidth = cells.reduce((maximum, cell) => {
				const text = cell.textContent.replace(/\s+/g, " ").trim();
				const style = window.getComputedStyle(cell);
				const canvas = enhance_scheduled_item_tables.measureCanvas
					|| (enhance_scheduled_item_tables.measureCanvas = document.createElement("canvas"));
				const context = canvas.getContext("2d");
				context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
				return Math.max(maximum, context.measureText(text).width + 30);
			}, 0);
			const maximumDefault = isDescription ? 420 : 220;
			const measured = Math.min(maximumDefault, Math.max(60, naturalWidth));
			const width = Math.max(60, Number(widths[index]) || measured);
			cols[index].style.width = `${width}px`;
		});
		const updateTableWidth = () => {
			table.style.width = `${cols.reduce((total, col) => total + col.getBoundingClientRect().width, 0)}px`;
		};
		updateTableWidth();
		headers.forEach((header, index) => {
			if (header.querySelector(".qcmc-scheduled-column-handle")) return;
			const handle = document.createElement("span");
			handle.className = "qcmc-scheduled-column-handle";
			handle.tabIndex = 0;
			handle.setAttribute("role", "separator");
			handle.setAttribute("aria-orientation", "vertical");
			handle.setAttribute("aria-label", __("Resize {0} column", [header.textContent.trim()]));
			header.appendChild(handle);
			handle.addEventListener("pointerdown", (event) => {
				event.preventDefault();
				const startX = event.clientX;
				const startWidth = cols[index].getBoundingClientRect().width || header.getBoundingClientRect().width;
				const move = (moveEvent) => {
					const width = Math.max(60, startWidth + moveEvent.clientX - startX);
					cols[index].style.width = `${width}px`;
					updateTableWidth();
				};
				const finish = () => {
					document.body.classList.remove("qcmc-scheduled-column-resizing");
					window.removeEventListener("pointermove", move);
					window.removeEventListener("pointerup", finish);
					widths[index] = Math.round(cols[index].getBoundingClientRect().width);
					try { localStorage.setItem(key, JSON.stringify(widths)); } catch (error) { /* Resizing still works without persistence. */ }
				};
				document.body.classList.add("qcmc-scheduled-column-resizing");
				window.addEventListener("pointermove", move);
				window.addEventListener("pointerup", finish, {once: true});
			});
		});
	});
}

function rows_for_schedule(frm, tableField, scheduleRow) {
	return (frm.doc[tableField] || []).filter(
		(row) => row.machine === scheduleRow.machine && row.plan_date === scheduleRow.plan_date,
	);
}

function format_plan_number(value, precision = 2) {
	return flt(value).toFixed(precision);
}

function dialog_grid_fields(fields, columnCount = 4) {
	const fieldsPerColumn = Math.ceil(fields.length / columnCount);
	const result = [{ fieldtype: "Section Break" }];
	for (let column = 0; column < columnCount; column += 1) {
		const columnFields = fields.slice(column * fieldsPerColumn, (column + 1) * fieldsPerColumn);
		if (!columnFields.length) break;
		if (column) result.push({ fieldtype: "Column Break" });
		result.push(...columnFields);
	}
	return result;
}

function inline_schedule_input(row, tableField, fieldname, options = {}) {
	const { text = false, precision = 2 } = options;
	const value = text
		? frappe.utils.escape_html(row[fieldname] || "")
		: format_plan_number(row[fieldname], precision);
	return `<input class="form-control input-xs js-inline-schedule-value"
		data-table="${tableField}" data-name="${row.name}" data-field="${fieldname}"
		data-value-type="${text ? "text" : "number"}" value="${value}"
		style="min-width: ${text ? "120px" : "72px"}; height: 28px; padding: 3px 6px">`;
}

function schedule_hours_summary_html(frm, scheduleRow, extrusion = false) {
	const totalPaidTime = 24;
	const rows = rows_for_schedule(
		frm,
		extrusion ? "extrusion_item_schedule" : "item_1_schedule",
		scheduleRow,
	);
	const totals = rows.reduce((result, row) => {
		result.plannedPaidHours += flt(extrusion ? row.paid_time : row.paid_hrs);
		result.vos += flt(row.vos);
		result.cmCo += flt(extrusion ? row.change_over : row.cm_co);
		result.stab += flt(extrusion ? row.stabilization : row.stab);
		return result;
	}, { plannedPaidHours: 0, vos: 0, cmCo: 0, stab: 0 });
	const remaining = totalPaidTime - totals.plannedPaidHours;
	const cells = [
		[__("Total Paid Time Hrs"), totalPaidTime],
		[__("Total Planned VOS Hrs"), totals.vos],
		[__("Total CM/CO Hrs"), totals.cmCo],
		[__("Total Stabilization Hrs"), totals.stab],
		[__("Remaining Paid Hrs"), remaining],
	];

	return `<div class="table-responsive" style="margin-top: 10px">
		<table class="table table-bordered table-condensed" style="width: auto; min-width: 680px; margin-bottom: 8px; white-space: nowrap">
			<thead><tr>${cells.map(([label]) => `<th>${label}</th>`).join("")}</tr></thead>
			<tbody><tr style="background-color: #fffec4; font-weight: 600">${cells.map(([, value]) => `<td>${format_plan_number(value)}</td>`).join("")}</tr></tbody>
		</table>
	</div>`;
}

function schedule_hour_totals(frm, scheduleRow, extrusion = false) {
	const rows = rows_for_schedule(
		frm,
		extrusion ? "extrusion_item_schedule" : "item_1_schedule",
		scheduleRow,
	);
	const totals = rows.reduce((result, row) => {
		result.paid += flt(extrusion ? row.paid_time : row.paid_hrs);
		result.vos += flt(row.vos);
		result.cmCo += flt(extrusion ? row.change_over : row.cm_co);
		result.stab += flt(extrusion ? row.stabilization : row.stab);
		return result;
	}, { paid: 0, vos: 0, cmCo: 0, stab: 0 });
	return { ...totals, remaining: Math.max(0, 24 - totals.paid) };
}

function refresh_machine_schedule_totals(frm, scheduleRow) {
	const totals = schedule_hour_totals(frm, scheduleRow, is_extrusion_section(frm.doc.section));
	Object.assign(scheduleRow, {
		total_paid_time_hrs: 24,
		total_planned_vos_hrs: totals.vos,
		total_cm_co_hrs: totals.cmCo,
		total_stabilization_hrs: totals.stab,
		remaining_paid_hrs: totals.remaining,
	});
	frm.refresh_field("machine_schedule");
}

function refresh_all_machine_schedule_totals(frm) {
	const extrusion = is_extrusion_section(frm.doc.section);
	for (const scheduleRow of frm.doc.machine_schedule || []) {
		const totals = schedule_hour_totals(frm, scheduleRow, extrusion);
		Object.assign(scheduleRow, {
			total_paid_time_hrs: 24,
			total_planned_vos_hrs: totals.vos,
			total_cm_co_hrs: totals.cmCo,
			total_stabilization_hrs: totals.stab,
			remaining_paid_hrs: totals.remaining,
		});
	}
	frm.refresh_field("machine_schedule");
}

function scheduled_items_html(frm, scheduleRow, expanded = false) {
	const escape = frappe.utils.escape_html;
	const hasFg1Item = rows_for_schedule(frm, "item_1_schedule", scheduleRow)
		.some((row) => row.product_code);
	const renderRows = (tableField, secondary = false) => {
		const rows = rows_for_schedule(frm, tableField, scheduleRow);
		if (!rows.length) return `<tr><td colspan="${secondary ? 11 : 18}" class="text-muted text-center">${__("No items added.")}</td></tr>`;
		return rows.map((row) => `
			<tr>
				${secondary ? `<td>${escape(row.fg1_product_code || "")}</td>` : ""}<td>${escape(row.product_code || "")}</td><td>${escape(row.product_description || "")}</td>
				<td>${row.cavs || 0}</td>
				${secondary ? "" : `<td>${inline_schedule_input(row, tableField, "paid_hrs")}</td><td>${inline_schedule_input(row, tableField, "vos")}</td><td>${inline_schedule_input(row, tableField, "cm_co")}</td><td>${inline_schedule_input(row, tableField, "stab")}</td><td>${format_plan_number(row.plan_hrs)}</td>`}
				<td>${format_plan_number(row.soph)}</td><td>${format_plan_number(row.std_weight_gm, 4)}</td><td>${secondary ? format_plan_number(row.daily_volume_qty) : inline_schedule_input(row, tableField, "daily_volume_qty")}</td><td>${format_plan_number(row.daily_volume_kgs)}</td>
				<td>${secondary ? format_plan_number(row.factor_rate) : inline_schedule_input(row, tableField, "f_rate")}</td><td>${secondary ? format_plan_number(row.cycle_time, 4) : inline_schedule_input(row, tableField, "cycle_time", { precision: 4 })}</td>
				${secondary ? "" : `<td>${inline_schedule_input(row, tableField, "remarks", { text: true })}</td><td>${inline_schedule_input(row, tableField, "mat_type", { text: true })}</td><td>${inline_schedule_input(row, tableField, "steam_regmt")}</td>`}
				<td class="text-nowrap"><button type="button" class="btn btn-xs btn-default js-edit-scheduled-item" data-table="${tableField}" data-name="${row.name}">${__("Edit")}</button> <button type="button" class="btn btn-xs btn-default js-delete-scheduled-item" data-table="${tableField}" data-name="${row.name}">${__("Remove")}</button></td>
			</tr>`).join("");
	};
	const table = (title, tableField, secondary = false) => {
		const addDisabled = secondary && !hasFg1Item;
		const disabledAttributes = addDisabled
			? ` disabled aria-disabled="true" title="${__("Add at least one FG 1 item first.")}"`
			: "";
		return `
		<div style="margin-top: 15px"><div class="flex justify-between align-center"><strong>${__(title)}</strong><button type="button" class="btn btn-xs btn-primary js-add-scheduled-item" data-table="${tableField}"${disabledAttributes}>${__("Add Row")}</button></div>
		<div class="table-responsive"><table class="table table-bordered table-condensed qcmc-scheduled-resizable-table" data-resize-key="${tableField}" style="margin-top: 6px; white-space: nowrap"><thead><tr>
		${secondary ? `<th>${__("FG 1 Item")}</th>` : ""}<th>${__("Prodcode")}</th><th>${__("Proddesc")}</th><th>${__("Cavs")}</th>
		${secondary ? "" : `<th>${__("PaidHrs")}</th><th>${__("VOS")}</th><th>${__("CM/CO")}</th><th>${__("Stab")}</th><th>${__("PlanHrs")}</th>`}
		<th>${__("SOPH")}</th><th>${__("StdWt(gm)")}</th><th>${__("Daily Vol Qty")}</th><th>${__("DailyVolKgs")}</th><th>${__(secondary ? "FactorRate" : "F.Rate")}</th><th>${__(secondary ? "CycleTime" : "C.T.")}</th>
		${secondary ? "" : `<th>${__("Remarks")}</th><th>${__("MatType")}</th><th>${__("SteamRegmt")}</th>`}<th>${__("Action")}</th>
		</tr></thead><tbody>${renderRows(tableField, secondary)}</tbody></table></div></div>`;
	};
	if (is_extrusion_section(frm.doc.section)) {
		return extrusion_items_html(frm, scheduleRow, expanded);
	}
	const expandButton = expanded ? "" : `<button class="btn btn-sm btn-default js-expand-schedule-editor">${__("Expand Schedule Editor")}</button>`;
	return `<div class="scheduled-items-editor"><div class="flex justify-between align-center">${schedule_hours_summary_html(frm, scheduleRow)}${expandButton}</div><h6 style="margin-top: 18px">${__("Scheduled FG Items for {0} on {1}", [scheduleRow.machine, frappe.datetime.str_to_user(scheduleRow.plan_date)])}</h6>${table("FG 1", "item_1_schedule")}${table("FG 2", "item_2_schedule", true)}</div>`;
}

function extrusion_items_html(frm, scheduleRow, expanded = false) {
	const escape = frappe.utils.escape_html;
	const rows = rows_for_schedule(frm, "extrusion_item_schedule", scheduleRow);
	const body = rows.length ? rows.map((row) => `<tr>
		<td>${escape(row.roll_code || "")}</td><td>${format_plan_number(row.std_weight_kg, 4)}</td><td>${escape(row.roll_description || "")}</td>
		<td>${inline_schedule_input(row, "extrusion_item_schedule", "used_for", { text: true })}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "paid_time")}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "vos")}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "change_over")}</td>
		<td>${inline_schedule_input(row, "extrusion_item_schedule", "stabilization")}</td><td>${format_plan_number(row.plan_hours)}</td><td>${format_plan_number(row.trim_percent)}</td><td>${format_plan_number(row.soph)}</td>
		<td>${inline_schedule_input(row, "extrusion_item_schedule", "number_of_kgs")}</td><td>${format_plan_number(row.number_of_rolls, 0)}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "remarks", { text: true })}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "color", { text: true })}</td>
		<td>${inline_schedule_input(row, "extrusion_item_schedule", "virgin")}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "reco")}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "colorant")}</td><td>${inline_schedule_input(row, "extrusion_item_schedule", "additives")}</td>
		<td class="text-nowrap"><button type="button" class="btn btn-xs btn-default js-edit-scheduled-item" data-table="extrusion_item_schedule" data-name="${row.name}">${__("Edit")}</button> <button type="button" class="btn btn-xs btn-default js-delete-scheduled-item" data-table="extrusion_item_schedule" data-name="${row.name}">${__("Remove")}</button></td>
	</tr>`).join("") : `<tr><td colspan="20" class="text-muted text-center">${__("No extrusion items added.")}</td></tr>`;
	const expandButton = expanded ? "" : `<button class="btn btn-sm btn-default js-expand-schedule-editor">${__("Expand Schedule Editor")}</button>`;
	return `<div class="scheduled-items-editor"><div class="flex justify-between align-center">${schedule_hours_summary_html(frm, scheduleRow, true)}${expandButton}</div><h6 style="margin-top: 18px">${__("Extrusion Items for {0} on {1}", [scheduleRow.machine, frappe.datetime.str_to_user(scheduleRow.plan_date)])}</h6>
		<div class="flex justify-between align-center"><strong>${__("Extrusion Item List")}</strong><button type="button" class="btn btn-xs btn-primary js-add-scheduled-item" data-table="extrusion_item_schedule">${__("Add Row")}</button></div>
		<div class="table-responsive"><table class="table table-bordered table-condensed qcmc-scheduled-resizable-table" data-resize-key="extrusion_item_schedule" style="margin-top: 6px; white-space: nowrap"><thead><tr>
		<th>${__("Rollcode")}</th><th>${__("StdWt")}</th><th>${__("Rolldesc")}</th><th>${__("Used For")}</th><th>${__("PaidTim")}</th><th>${__("VOS")}</th><th>${__("C.O.")}</th><th>${__("Stab")}</th><th>${__("PlanHrs")}</th><th>${__("% Trim")}</th><th>${__("SOPH")}</th><th>${__("NoofKgs")}</th><th>${__("NoofRolls")}</th><th>${__("Remarks")}</th><th>${__("Color")}</th><th>${__("Virgin")}</th><th>${__("Reco")}</th><th>${__("Colorant")}</th><th>${__("Additives")}</th><th>${__("Action")}</th>
		</tr></thead><tbody>${body}</tbody></table></div></div>`;
}

function bind_scheduled_item_actions(wrapper, frm, scheduleRow) {
	wrapper.find(".js-expand-schedule-editor").on("click", function() {
		open_expanded_schedule_editor(frm, scheduleRow);
	});
	wrapper.find(".js-add-scheduled-item").on("click", function(event) {
		event.preventDefault();
		event.stopPropagation();
		open_scheduled_item_dialog(frm, scheduleRow, this.dataset.table);
	});
	wrapper.find(".js-edit-scheduled-item").on("click", function(event) {
		event.preventDefault();
		event.stopPropagation();
		open_scheduled_item_dialog(frm, scheduleRow, this.dataset.table, this.dataset.name);
	});
	wrapper.find(".js-inline-schedule-value").on("change", async function() {
		const tableField = this.dataset.table;
		const row = locals[frm.fields_dict[tableField].df.options]?.[this.dataset.name];
		if (!row) return;
		const fieldname = this.dataset.field;
		const value = this.dataset.valueType === "number" ? flt(this.value) : this.value;
		const hoursField = tableField === "extrusion_item_schedule" ? "paid_time" : "paid_hrs";
		if (tableField === "item_1_schedule" && fieldname === "daily_volume_qty") {
			if (value < 0 || flt(row.soph) <= 0) {
				frappe.show_alert({ message: __("Daily Vol Qty requires an SOPH greater than zero and cannot be negative."), indicator: "orange" });
				this.value = format_plan_number(row.daily_volume_qty);
				return;
			}
			const paidHours = value / flt(row.soph) + flt(row.vos) + flt(row.cm_co) + flt(row.stab);
			if (!validate_slot_paid_hours(frm, scheduleRow, tableField, "paid_hrs", paidHours, row)) {
				this.value = format_plan_number(row.daily_volume_qty);
				return;
			}
			await frappe.model.set_value(row.doctype, row.name, "paid_hrs", paidHours);
			calculate_plan_hours(frm, row.doctype, row.name);
			refresh_machine_schedule_totals(frm, scheduleRow);
			frm.dirty();
			refresh_expanded_schedule_editor(frm, scheduleRow);
			return;
		}
		if (tableField === "extrusion_item_schedule" && fieldname === "number_of_kgs") {
			const soph = flt(row.soph);
			if (value < 0 || soph <= 0) {
				frappe.show_alert({ message: __("NoofKgs requires SOPH greater than zero and cannot be negative."), indicator: "orange" });
				this.value = format_plan_number(row.number_of_kgs);
				return;
			}
			const paidTime = value / soph + flt(row.vos) + flt(row.change_over) + flt(row.stabilization);
			if (!validate_slot_paid_hours(frm, scheduleRow, tableField, "paid_time", paidTime, row)) {
				this.value = format_plan_number(row.number_of_kgs);
				return;
			}
			await frappe.model.set_value(row.doctype, row.name, "paid_time", paidTime);
			calculate_extrusion_output(frm, row.doctype, row.name);
			refresh_machine_schedule_totals(frm, scheduleRow);
			frm.dirty();
			refresh_expanded_schedule_editor(frm, scheduleRow);
			return;
		}
		if (fieldname === hoursField && !validate_slot_paid_hours(frm, scheduleRow, tableField, hoursField, value, row)) {
			this.value = format_plan_number(row[fieldname]);
			return;
		}
		await frappe.model.set_value(row.doctype, row.name, fieldname, value);
		if (tableField === "extrusion_item_schedule") calculate_extrusion_output(frm, row.doctype, row.name);
		else calculate_plan_hours(frm, row.doctype, row.name);
		refresh_machine_schedule_totals(frm, scheduleRow);
		frm.dirty();
		refresh_expanded_schedule_editor(frm, scheduleRow);
	});
	wrapper.find(".js-delete-scheduled-item").on("click", function(event) {
		event.preventDefault();
		event.stopPropagation();
		const deletedRow = locals[frm.fields_dict[this.dataset.table].df.options]?.[this.dataset.name];
		if (this.dataset.table === "item_1_schedule" && deletedRow) {
			for (const secondaryRow of rows_for_schedule(frm, "item_2_schedule", scheduleRow)) {
				if (secondaryRow.fg1_product_code === deletedRow.product_code) {
					frappe.model.clear_doc(secondaryRow.doctype, secondaryRow.name);
				}
			}
			frm.refresh_field("item_2_schedule");
		}
		frappe.model.clear_doc(frm.fields_dict[this.dataset.table].df.options, this.dataset.name);
		frm.refresh_field(this.dataset.table);
		frm.dirty();
		refresh_machine_schedule_totals(frm, scheduleRow);
		render_possible_sales_orders(frm, scheduleRow.doctype, scheduleRow.name);
		refresh_expanded_schedule_editor(frm, scheduleRow);
	});
}

function open_scheduled_item_dialog(frm, scheduleRow, tableField, rowName = null, initialProduct = null) {
	const extrusion = tableField === "extrusion_item_schedule";
	const consumesPaidHours = extrusion || tableField === "item_1_schedule";
	const remainingPaidHours = schedule_hour_totals(frm, scheduleRow, extrusion).remaining;
	if (!rowName && consumesPaidHours && remainingPaidHours <= 0.000001) {
		frappe.show_alert({
			message: __("Remaining paid hours are already 0 for this machine and date. You may add a row with 0 paid hours."),
			indicator: "orange",
		});
	}
	if (tableField === "extrusion_item_schedule") {
		open_extrusion_item_dialog(frm, scheduleRow, rowName, initialProduct);
		return;
	}
	const secondary = tableField === "item_2_schedule";
	const existing = rowName ? locals[frm.fields_dict[tableField].df.options]?.[rowName] : null;
	const fg1Rows = rows_for_schedule(frm, "item_1_schedule", scheduleRow);
	if (secondary && !existing && !fg1Rows.some((row) => row.product_code)) {
		frappe.show_alert({
			message: __("Add at least one FG 1 item before adding an FG 2 item."),
			indicator: "orange",
		});
		return;
	}
	const defaultFg1Product = existing?.fg1_product_code || (fg1Rows.length === 1 ? fg1Rows[0].product_code : null);
	let dialog;
	const numeric = (fieldname, label, read_only = false, defaultValue = 0, precision = 2) => ({ fieldname, label, fieldtype: "Float", read_only, default: existing?.[fieldname] ?? defaultValue, precision });
	const fields = [
		{ fieldname: "machine", label: __("Machine"), fieldtype: "Link", options: "Workstation", read_only: 1, default: scheduleRow.machine },
		{ fieldname: "plan_date", label: __("Plan Date"), fieldtype: "Date", read_only: 1, default: scheduleRow.plan_date },
		...(secondary ? [{ fieldname: "fg1_product_code", label: __("FG 1 Item"), fieldtype: "Link", options: "Item", reqd: 1, default: defaultFg1Product, get_query: () => ({ filters: { name: ["in", fg1Rows.map((row) => row.product_code)] } }) }] : []),
		{ fieldname: "product_code", label: __("Prodcode"), fieldtype: secondary ? "Link" : "Autocomplete", options: secondary ? "Item" : [{ value: "NS", label: "NS", description: __("NO SCHEDULE RUN") }], ignore_validation: secondary ? 0 : 1, reqd: 1, default: existing?.product_code || initialProduct, get_query: () => secondary
			? { query: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_machine_fg_items", filters: { machine: scheduleRow.machine } }
			: { query: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_machine_fg_item_options", params: { machine: scheduleRow.machine } }, onchange: () => load_dialog_product_details(dialog, scheduleRow.machine, secondary, frm, scheduleRow) },
		{ fieldname: "product_description", label: __("Proddesc"), fieldtype: "Data", read_only: 1, default: existing?.product_description },
		{ fieldname: "cavs", label: __("Cavs"), fieldtype: "Int", read_only: 1, default: existing?.cavs },
	];
	if (!secondary) fields.push(numeric("paid_hrs", "PaidHrs", false, remainingPaidHours), numeric("vos", "VOS"), numeric("cm_co", "CM/CO"), numeric("stab", "Stab"), numeric("plan_hrs", "PlanHrs", true, remainingPaidHours));
	fields.push(numeric("soph", "SOPH", true), numeric("std_weight_gm", "StdWt(gm)", true, 0, 4), numeric("daily_volume_qty", "Daily Vol Qty", secondary), numeric("daily_volume_kgs", "DailyVolKgs", true), numeric(secondary ? "factor_rate" : "f_rate", secondary ? "FactorRate" : "F.Rate", secondary, 100), numeric("cycle_time", secondary ? "CycleTime" : "C.T.", secondary, 0, 4));
	if (!secondary) fields.push(
		{ fieldname: "remarks", label: __("Remarks"), fieldtype: "Small Text", default: existing?.remarks },
		{ fieldname: "mat_type", label: __("MatType"), fieldtype: "Data", default: existing?.mat_type },
		numeric("steam_regmt", "SteamRegmt"),
	);
	dialog = new frappe.ui.Dialog({ title: __(rowName ? "Edit {0}" : "Add {0}", [secondary ? "FG 2" : "FG 1"]), size: "extra-large", fields: dialog_grid_fields(fields), primary_action_label: __("Save Row"), primary_action(values) {
		if (!secondary && !apply_dialog_daily_volume(values)) return;
		if (!secondary && !validate_slot_paid_hours(frm, scheduleRow, tableField, "paid_hrs", values.paid_hrs, existing)) return;
		const target = existing || frm.add_child(tableField);
		const previousProductCode = target.product_code;
		Object.assign(target, values, { machine: scheduleRow.machine, plan_date: scheduleRow.plan_date });
		if (!secondary && previousProductCode && previousProductCode !== target.product_code) {
			for (const secondaryRow of rows_for_schedule(frm, "item_2_schedule", scheduleRow)) {
				if (secondaryRow.fg1_product_code === previousProductCode) secondaryRow.fg1_product_code = target.product_code;
			}
		}
		if (!secondary) update_linked_secondary_rows(frm, target);
		frm.refresh_field(tableField);
		frm.dirty();
		refresh_machine_schedule_totals(frm, scheduleRow);
		dialog.hide();
		refresh_expanded_schedule_editor(frm, scheduleRow);
		keep_schedule_detail_open(frm, scheduleRow);
	} });
	for (const fieldname of ["paid_hrs", "vos", "cm_co", "stab"]) {
		if (dialog.fields_dict[fieldname]) {
			dialog.fields_dict[fieldname].df.onchange = () => calculate_dialog_plan_hours(dialog);
		}
	}
	if (!secondary) {
		dialog.fields_dict.daily_volume_qty.df.onchange = () => calculate_dialog_paid_hours_from_volume(dialog);
	}
	if (dialog.fields_dict.fg1_product_code) dialog.fields_dict.fg1_product_code.df.onchange = () => calculate_dialog_volume(dialog, true, frm, scheduleRow);
	dialog.show();
	if (secondary) calculate_dialog_volume(dialog, true, frm, scheduleRow);
	else calculate_dialog_plan_hours(dialog);
	if (initialProduct) load_dialog_product_details(dialog, scheduleRow.machine, secondary, frm, scheduleRow);
}

function open_extrusion_item_dialog(frm, scheduleRow, rowName = null, initialProduct = null) {
	const tableField = "extrusion_item_schedule";
	const existing = rowName ? locals[frm.fields_dict[tableField].df.options]?.[rowName] : null;
	const remainingPaidHours = schedule_hour_totals(frm, scheduleRow, true).remaining;
	let dialog;
	const numeric = (fieldname, label, read_only = false, defaultValue = 0, precision = 2) => ({ fieldname, label: __(label), fieldtype: "Float", read_only, default: existing?.[fieldname] ?? defaultValue, precision });
	const fields = [
		{ fieldname: "machine", label: __("Machine"), fieldtype: "Link", options: "Workstation", read_only: 1, default: scheduleRow.machine },
		{ fieldname: "plan_date", label: __("Plan Date"), fieldtype: "Date", read_only: 1, default: scheduleRow.plan_date },
		{ fieldname: "roll_code", label: __("Rollcode"), fieldtype: "Link", options: "Item", reqd: 1, default: existing?.roll_code || initialProduct, get_query: () => ({ query: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_machine_fg_items", filters: { machine: scheduleRow.machine } }), onchange: () => load_extrusion_dialog_details(dialog, scheduleRow.machine) },
		numeric("std_weight_kg", "StdWt", true, 0, 4),
		{ fieldname: "roll_description", label: __("Rolldesc"), fieldtype: "Data", read_only: 1, default: existing?.roll_description },
		{ fieldname: "used_for", label: __("Used For"), fieldtype: "Data", default: existing?.used_for },
		numeric("paid_time", "PaidTim", false, remainingPaidHours), numeric("vos", "VOS"), numeric("change_over", "C.O."), numeric("stabilization", "Stab"), numeric("plan_hours", "PlanHrs", true, remainingPaidHours), numeric("trim_percent", "% Trim", true), numeric("soph", "SOPH", true), numeric("number_of_kgs", "NoofKgs"), numeric("number_of_rolls", "NoofRolls", true, 0, 0),
		{ fieldname: "remarks", label: __("Remarks"), fieldtype: "Small Text", default: existing?.remarks },
		{ fieldname: "color", label: __("Color"), fieldtype: "Data", default: existing?.color },
		numeric("virgin", "Virgin"), numeric("reco", "Reco"), numeric("colorant", "Colorant"), numeric("additives", "Additives"),
	];
	dialog = new frappe.ui.Dialog({ title: __(rowName ? "Edit Extrusion Item" : "Add Extrusion Item"), size: "extra-large", fields: dialog_grid_fields(fields), primary_action_label: __("Save Row"), primary_action(values) {
		if (!apply_extrusion_dialog_kgs(values)) return;
		if (!validate_slot_paid_hours(frm, scheduleRow, tableField, "paid_time", values.paid_time, existing)) return;
		const target = existing || frm.add_child(tableField);
		Object.assign(target, values, { machine: scheduleRow.machine, plan_date: scheduleRow.plan_date });
		frm.refresh_field(tableField); frm.dirty(); refresh_machine_schedule_totals(frm, scheduleRow); dialog.hide(); refresh_expanded_schedule_editor(frm, scheduleRow); keep_schedule_detail_open(frm, scheduleRow);
	} });
	for (const fieldname of ["paid_time", "vos", "change_over", "stabilization"]) dialog.fields_dict[fieldname].df.onchange = () => calculate_extrusion_dialog_output(dialog);
	dialog.fields_dict.number_of_kgs.df.onchange = () => calculate_extrusion_dialog_paid_time_from_kgs(dialog);
	dialog.show(); calculate_extrusion_dialog_output(dialog);
	if (initialProduct) load_extrusion_dialog_details(dialog, scheduleRow.machine);
}

async function load_extrusion_dialog_details(dialog, machine) {
	const itemCode = dialog.get_value("roll_code"); if (!itemCode) return;
	const response = await frappe.call({ method: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_item_production_details", args: { item_code: itemCode, machine } });
	const details = response.message || {};
	dialog.set_value("std_weight_kg", details.roll_standard_weight_gm || 0);
	dialog.set_value("roll_description", details.product_description || "");
	dialog.set_value("trim_percent", details.trim_percent || 0);
	dialog.set_value("soph", details.soph || 0);
	calculate_extrusion_dialog_output(dialog);
}

function calculate_extrusion_dialog_output(dialog) {
	const planHours = calculate_net_paid_hours(dialog.get_value("paid_time"), dialog.get_value("vos"), dialog.get_value("change_over"), dialog.get_value("stabilization"));
	const kgs = planHours * flt(dialog.get_value("soph"));
	dialog.fields_dict.plan_hours.set_input(planHours);
	dialog.fields_dict.number_of_kgs.set_input(kgs);
	dialog.fields_dict.number_of_rolls.set_input(flt(dialog.get_value("std_weight_kg")) ? Math.floor(kgs / flt(dialog.get_value("std_weight_kg"))) : 0);
}

function calculate_extrusion_dialog_paid_time_from_kgs(dialog) {
	const kgs = flt(dialog.get_value("number_of_kgs"));
	const soph = flt(dialog.get_value("soph"));
	if (kgs < 0 || soph <= 0) return;

	const planHours = kgs / soph;
	const paidTime = planHours
		+ flt(dialog.get_value("vos"))
		+ flt(dialog.get_value("change_over"))
		+ flt(dialog.get_value("stabilization"));
	const standardWeight = flt(dialog.get_value("std_weight_kg"));
	dialog.fields_dict.plan_hours.set_input(planHours);
	dialog.fields_dict.paid_time.set_input(paidTime);
	dialog.fields_dict.number_of_rolls.set_input(standardWeight ? Math.floor(kgs / standardWeight) : 0);
}

function apply_extrusion_dialog_kgs(values) {
	const kgs = flt(values.number_of_kgs);
	const soph = flt(values.soph);
	const prodcode = values.roll_code || values.product_code || "";
	if (prodcode.startsWith("NS")) {
		values.plan_hours = calculate_net_paid_hours(
			values.paid_time,
			values.vos,
			values.change_over,
			values.stabilization,
		);
		values.number_of_kgs = 0;
		values.number_of_rolls = 0;
		return true;
	}
	if (kgs < 0 || soph <= 0) {
		frappe.msgprint({
			title: __("Invalid NoofKgs"),
			indicator: "red",
			message: kgs < 0
				? __("NoofKgs cannot be negative.")
				: __("NoofKgs requires an SOPH greater than zero."),
		});
		return false;
	}

	values.plan_hours = kgs / soph;
	values.paid_time = values.plan_hours
		+ flt(values.vos)
		+ flt(values.change_over)
		+ flt(values.stabilization);
	values.number_of_rolls = flt(values.std_weight_kg) ? Math.floor(kgs / flt(values.std_weight_kg)) : 0;
	return true;
}

function keep_schedule_detail_open(frm, scheduleRow) {
	if (expandedScheduleEditors.has(scheduleRow.name)) {
		refresh_expanded_schedule_editor(frm, scheduleRow);
		return;
	}
	setTimeout(() => {
		const gridRow = frm.fields_dict.machine_schedule?.grid?.grid_rows_by_docname?.[scheduleRow.name];
		if (!gridRow) return;
		gridRow.toggle_view(true, () => {
			render_possible_sales_orders(frm, scheduleRow.doctype, scheduleRow.name);
		});
	}, 100);
}

async function load_dialog_product_details(dialog, machine, secondary, frm = null, scheduleRow = null) {
	const productCode = dialog.get_value("product_code"); if (!productCode) return;
	const response = await frappe.call({ method: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_item_production_details", args: { item_code: productCode, machine } });
	const details = response.message || {};
	for (const fieldname of ["product_description", "cavs", "soph", "std_weight_gm", "cycle_time"]) dialog.set_value(fieldname, details[fieldname] || 0);
	calculate_dialog_volume(dialog, secondary, frm, scheduleRow);
}

function calculate_dialog_volume(dialog, secondary, frm = null, scheduleRow = null) {
	if (secondary) {
		const parent = rows_for_schedule(frm, "item_1_schedule", scheduleRow)
			.find((row) => row.product_code === dialog.get_value("fg1_product_code"));
		const factorRate = flt(parent?.f_rate);
		dialog.set_value("factor_rate", factorRate);
		dialog.set_value("cycle_time", flt(parent?.cycle_time));
		const quantity = flt(parent?.daily_volume_qty) * factorRate / 100;
		dialog.fields_dict.daily_volume_qty.set_input(quantity);
		dialog.fields_dict.daily_volume_kgs.set_input(flt(dialog.get_value("std_weight_gm")) * quantity / 1000);
		return;
	}
	const hours = calculate_net_paid_hours(
		dialog.get_value("paid_hrs"),
		dialog.get_value("vos"),
		dialog.get_value("cm_co"),
		dialog.get_value("stab"),
	);
	const quantity = hours * flt(dialog.get_value("soph"));
	dialog.fields_dict.daily_volume_qty.set_input(quantity);
	dialog.fields_dict.daily_volume_kgs.set_input(flt(dialog.get_value("std_weight_gm")) * quantity / 1000);
}

function calculate_dialog_plan_hours(dialog) {
	const planHours = calculate_net_paid_hours(
		dialog.get_value("paid_hrs"),
		dialog.get_value("vos"),
		dialog.get_value("cm_co"),
		dialog.get_value("stab"),
	);
	dialog.fields_dict.plan_hrs.set_input(planHours);
	calculate_dialog_volume(dialog, false);
}

function calculate_dialog_paid_hours_from_volume(dialog) {
	const quantity = flt(dialog.get_value("daily_volume_qty"));
	const soph = flt(dialog.get_value("soph"));
	if (quantity < 0 || soph <= 0) return;

	const planHours = quantity / soph;
	const paidHours = planHours
		+ flt(dialog.get_value("vos"))
		+ flt(dialog.get_value("cm_co"))
		+ flt(dialog.get_value("stab"));
	dialog.fields_dict.plan_hrs.set_input(planHours);
	dialog.fields_dict.paid_hrs.set_input(paidHours);
	dialog.fields_dict.daily_volume_kgs.set_input(
		flt(dialog.get_value("std_weight_gm")) * quantity / 1000,
	);
}

function apply_dialog_daily_volume(values) {
	const quantity = flt(values.daily_volume_qty);
	const soph = flt(values.soph);
	const prodcode = values.roll_code || values.product_code || "";
	if (prodcode.startsWith("NS")) {
		values.plan_hrs = calculate_net_paid_hours(
			values.paid_hrs,
			values.vos,
			values.cm_co,
			values.stab,
		);
		values.daily_volume_qty = 0;
		values.daily_volume_kgs = 0;
		return true;
	}
	if (quantity < 0 || soph <= 0) {
		frappe.msgprint({
			title: __("Invalid Daily Volume Qty"),
			indicator: "red",
			message: quantity < 0
				? __("Daily Vol Qty cannot be negative.")
				: __("Daily Vol Qty requires an SOPH greater than zero."),
		});
		return false;
	}

	values.plan_hrs = quantity / soph;
	values.paid_hrs = values.plan_hrs
		+ flt(values.vos)
		+ flt(values.cm_co)
		+ flt(values.stab);
	values.daily_volume_kgs = flt(values.std_weight_gm) * quantity / 1000;
	return true;
}

async function add_scheduled_item(frm, tableField, scheduleRow, productCode) {
	const row = frm.add_child(tableField, {
		machine: scheduleRow.machine,
		plan_date: scheduleRow.plan_date,
		product_code: productCode,
		paid_hrs: 24,
		plan_hrs: 24,
		...(tableField === "item_1_schedule" ? { f_rate: 100 } : { factor_rate: 100 }),
	});
	await populate_production_item(frm, row.doctype, row.name);
	frm.refresh_field(tableField);
	refresh_machine_schedule_totals(frm, scheduleRow);
}

async function populate_production_item(frm, cdt, cdn) {
	const row = frappe.get_doc(cdt, cdn);
	if (!row.product_code || !row.machine) return;
	const response = await frappe.call({
		method: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_item_production_details",
		args: { item_code: row.product_code, machine: row.machine },
	});
	const details = response.message || {};
	for (const fieldname of ["product_description", "cavs", "soph", "std_weight_gm", "cycle_time"]) {
		await frappe.model.set_value(cdt, cdn, fieldname, details[fieldname] || 0);
	}
	calculate_daily_volume(frm, cdt, cdn);
}

async function populate_extrusion_item(frm, cdt, cdn) {
	const row = frappe.get_doc(cdt, cdn);
	if (!row.roll_code || !row.machine) return;
	const response = await frappe.call({
		method: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_item_production_details",
		args: { item_code: row.roll_code, machine: row.machine },
	});
	const details = response.message || {};
	for (const [fieldname, value] of Object.entries({
		std_weight_kg: details.roll_standard_weight_gm,
		roll_description: details.product_description,
		trim_percent: details.trim_percent,
		soph: details.soph,
	})) {
		await frappe.model.set_value(cdt, cdn, fieldname, value || 0);
	}
	calculate_extrusion_output(frm, cdt, cdn);
}

function calculate_extrusion_output(frm, cdt, cdn) {
	const row = frappe.get_doc(cdt, cdn);
	const planHours = calculate_net_paid_hours(row.paid_time, row.vos, row.change_over, row.stabilization);
	const kgs = planHours * flt(row.soph);
	frappe.model.set_value(cdt, cdn, "plan_hours", planHours);
	frappe.model.set_value(cdt, cdn, "number_of_kgs", kgs);
	frappe.model.set_value(cdt, cdn, "number_of_rolls", flt(row.std_weight_kg) ? Math.floor(kgs / flt(row.std_weight_kg)) : 0);
}

function calculate_daily_volume(frm, cdt, cdn) {
	const row = frappe.get_doc(cdt, cdn);
	let quantity;
	if (row.doctype === "Weekly Production Plan Secondary Item") {
		const parent = (frm.doc.item_1_schedule || []).find((candidate) =>
			candidate.machine === row.machine
			&& candidate.plan_date === row.plan_date
			&& candidate.product_code === row.fg1_product_code
		);
		frappe.model.set_value(cdt, cdn, "factor_rate", flt(parent?.f_rate));
		frappe.model.set_value(cdt, cdn, "cycle_time", flt(parent?.cycle_time));
		quantity = flt(parent?.daily_volume_qty) * flt(parent?.f_rate) / 100;
	} else {
		const hours = calculate_net_paid_hours(row.paid_hrs, row.vos, row.cm_co, row.stab);
		quantity = hours * flt(row.soph);
	}
	frappe.model.set_value(cdt, cdn, "daily_volume_qty", quantity);
	frappe.model.set_value(cdt, cdn, "daily_volume_kgs", flt(row.std_weight_gm) * quantity / 1000);
	if (row.doctype === "Weekly Production Plan Item") update_linked_secondary_rows(frm, row, quantity);
}

function update_linked_secondary_rows(frm, parentRow, parentQuantity = null) {
	const quantity = parentQuantity === null ? flt(parentRow.daily_volume_qty) : flt(parentQuantity);
	for (const row of frm.doc.item_2_schedule || []) {
		if (
			row.machine !== parentRow.machine
			|| row.plan_date !== parentRow.plan_date
			|| row.fg1_product_code !== parentRow.product_code
		) continue;
		frappe.model.set_value(row.doctype, row.name, "factor_rate", flt(parentRow.f_rate));
		frappe.model.set_value(row.doctype, row.name, "cycle_time", flt(parentRow.cycle_time));
		const secondaryQuantity = quantity * flt(parentRow.f_rate) / 100;
		frappe.model.set_value(row.doctype, row.name, "daily_volume_qty", secondaryQuantity);
		frappe.model.set_value(row.doctype, row.name, "daily_volume_kgs", flt(row.std_weight_gm) * secondaryQuantity / 1000);
	}
}

function calculate_plan_hours(frm, cdt, cdn) {
	const row = frappe.get_doc(cdt, cdn);
	const planHours = calculate_net_paid_hours(row.paid_hrs, row.vos, row.cm_co, row.stab);
	frappe.model.set_value(cdt, cdn, "plan_hrs", planHours);
	calculate_daily_volume(frm, cdt, cdn);
}

function calculate_net_paid_hours(paidHours, vos, cmCo, stab) {
	return flt(paidHours) - flt(vos) - flt(cmCo) - flt(stab);
}

function validate_slot_paid_hours(frm, scheduleRow, tableField, hoursField, requestedHours, existing = null) {
	const usedHours = rows_for_schedule(frm, tableField, scheduleRow)
		.filter((row) => !existing || row.name !== existing.name)
		.reduce((total, row) => total + flt(row[hoursField]), 0);
	const availableHours = Math.max(0, 24 - usedHours);
	const enteredHours = flt(requestedHours);
	if (enteredHours >= 0 && enteredHours <= availableHours + 0.000001) return true;

	frappe.msgprint({
		title: __("Paid Hours Exceeded"),
		indicator: "red",
		message: enteredHours < 0
			? __("Paid hours cannot be negative.")
			: __("Only {0} paid hour(s) remain for {1} on {2}. You entered {3}.", [
				format_plan_number(availableHours),
				scheduleRow.machine,
				frappe.datetime.str_to_user(scheduleRow.plan_date),
				format_plan_number(enteredHours),
			]),
	});
	return false;
}

function is_extrusion_section(section) {
	return String(section || "").trim().toUpperCase().startsWith("EXTRUSION");
}

async function refresh_machine_schedule(frm) {
	if (!frm.doc.start_date) {
		await frm.set_value("end_date", null);
		await frm.set_value("record_no", null);
		clear_generated_schedule(frm);
		return;
	}

	await frm.set_value("end_date", frappe.datetime.add_days(frm.doc.start_date, 13));
	if (!frm.doc.company || !frm.doc.section) {
		await frm.set_value("record_no", null);
		clear_generated_schedule(frm);
		return;
	}

	const requestedCompany = frm.doc.company;
	const requestedSection = frm.doc.section;
	const requestedStartDate = frm.doc.start_date;
	const response = await frappe.call({
		method: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.get_machine_schedule",
		args: {
			company: requestedCompany,
			section: requestedSection,
			start_date: requestedStartDate,
		},
		freeze: true,
		freeze_message: __("Building 14-day machine schedule..."),
	});

	if (
		frm.doc.company !== requestedCompany
		|| frm.doc.section !== requestedSection
		|| frm.doc.start_date !== requestedStartDate
	) return;

	const schedule = response.message || {};
	await frm.set_value("end_date", schedule.end_date || null);
	await frm.set_value("record_no", schedule.record_no || null);
	frm.clear_table("machine_schedule");
	for (const row of schedule.rows || []) {
		frm.add_child("machine_schedule", row);
	}
	frm.refresh_field("machine_schedule");
	set_grid_read_only(frm);

	if (!(schedule.rows || []).length) {
		frappe.msgprint(__("No enabled Workstations are assigned to Plant Floor {0}.", [requestedSection]));
	}
}

function clear_generated_schedule(frm) {
	frm.clear_table("machine_schedule");
	frm.refresh_field("machine_schedule");
}

function set_grid_read_only(frm) {
	const grid = frm.fields_dict.machine_schedule?.grid;
	if (!grid) return;
	grid.cannot_add_rows = true;
	grid.cannot_delete_rows = true;
	grid.wrapper.find(".grid-add-row, .grid-remove-rows, .grid-delete-row").hide();
}

function setup_machine_schedule_editor_launcher(frm) {
	const grid = frm.fields_dict.machine_schedule?.grid;
	if (!grid) return;
	const redirectGridRow = (gridRow) => {
		if (gridRow?.grid !== grid || !gridRow.doc || gridRow.__qcmcScheduleRedirect) return;
		gridRow.__qcmcScheduleRedirect = true;
		gridRow.toggle_view = () => open_expanded_schedule_editor(frm, gridRow.doc);
	};
	grid.grid_rows.forEach(redirectGridRow);
	$(frm.wrapper)
		.off("grid-row-render.qcmc-schedule-detail")
		.on("grid-row-render.qcmc-schedule-detail", (_event, gridRow) => redirectGridRow(gridRow));
}

function show_production_plan_import_dialog(frm) {
	if (!frm.doc.section || !frm.doc.start_date) {
		frappe.msgprint(__("Select the Section and Start Date first."));
		return;
	}

	const dialog = new frappe.ui.Dialog({
		title: __("Import Production Plan"),
		fields: [
			{
				fieldname: "file_url",
				fieldtype: "Attach",
				label: __("Production Plan Excel"),
				reqd: 1,
			},
		],
		primary_action_label: __("Import"),
		async primary_action(values) {
			await import_production_plan(frm, values.file_url);
			dialog.hide();
		},
	});
	dialog.show();
}

async function import_production_plan(frm, fileUrl) {
	if (frm.doc.docstatus !== 0) {
		frappe.msgprint(__("Production Plan Excel can only be imported while the plan is Active."));
		return;
	}
	if (is_extrusion_section(frm.doc.section)) {
		frappe.msgprint(__("Production Plan Excel can only be imported for FG plans, not Extrusion plans."));
		return;
	}
	if (!fileUrl || !frm.doc.section || !frm.doc.start_date) {
		frappe.msgprint(__("Select the Section, Start Date, and Production Plan Excel file first."));
		return;
	}
	const occupiedSlots = [
		...(frm.doc.item_1_schedule || []),
		...(frm.doc.item_2_schedule || []),
	].map((row) => ({
		machine: row.machine,
		plan_date: row.plan_date,
	}));
	const response = await frappe.call({
		method: "qcmc_logic.qcmc_logics.doctype.weekly_production_plan.weekly_production_plan.import_production_plan",
		args: {
			file_url: fileUrl,
			section: frm.doc.section,
			start_date: frm.doc.start_date,
			plan_name: frm.is_new() ? null : frm.doc.name,
			occupied_slots: JSON.stringify(occupiedSlots),
		},
		freeze: true,
		freeze_message: __("Reading and scheduling production plan..."),
	});
	const result = response.message || {};
	for (const values of result.rows || []) {
		Object.assign(frm.add_child("item_1_schedule"), values);
	}
	frm.refresh_field("item_1_schedule");
	frm.dirty();
	render_production_plan_import_results(frm, result);

	const message = __("Scheduled {0} of {1} product(s) into {2} daily row(s).", [
		result.scheduled_products || 0,
		result.source_rows || 0,
		(result.rows || []).length,
	]);
	frappe.show_alert({ message, indicator: (result.unassigned || []).length ? "orange" : "green" }, 7);
}

function render_production_plan_import_results(frm, result) {
	const wrapper = frm.fields_dict.import_results?.$wrapper;
	if (!wrapper) return;

	const unassigned = result.unassigned || [];
	if (!unassigned.length) {
		wrapper.html(`
			<div class="alert alert-success" style="margin: 15px 0">
				<strong>${__("Excel Import Result")}</strong><br>
				${__("All products with a positive For Production quantity were scheduled.")}
			</div>
		`);
		return;
	}

	const escape = frappe.utils.escape_html;
	const rows = unassigned.map((row) => `
		<tr>
			<td>${escape((row.excel_rows || []).join(", "))}</td>
			<td>${escape(row.product_code || "")}</td>
			<td class="text-right">${format_number(row.for_production_qty || 0)}</td>
			<td>${escape(row.reason || "")}</td>
		</tr>
	`).join("");

	wrapper.html(`
		<div class="alert alert-warning" style="margin: 15px 0 8px">
			<strong>${__("Products Not Scheduled")}</strong><br>
			${__("The following Excel rows could not be fully assigned. Update the machine schedule or BOM workstation, then import again.")}
		</div>
		<div class="table-responsive" style="margin-bottom: 15px">
			<table class="table table-bordered table-condensed">
				<thead><tr>
					<th>${__("Excel Row")}</th>
					<th>${__("Product Code")}</th>
					<th class="text-right">${__("Remaining Qty")}</th>
					<th>${__("Reason")}</th>
				</tr></thead>
				<tbody>${rows}</tbody>
			</table>
		</div>
	`);
}
