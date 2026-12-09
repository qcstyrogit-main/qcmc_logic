# Manufacturing backend readiness audit

Audited 2026-12-07 at `706fd63`. Evidence classes: **S** current source, **H** prior execution documented in `../manufacturing_process_card_mvp.md`, **D** current read-only database, **U** untested implementation. No D evidence was available; no transaction or test was run. Findings are stable IDs.

## Inventory and enforcement

| Area | Standard ERPNext | QCMC source and enforcement | Status |
|---|---|---|---|
| Planning | Sales Order, Production Plan, Work Order, BOM | `api/work_order_job_card.py`; no end-to-end Sales Order planning evidence | Partial |
| Shift | Job Card/Workstation | `qcmc_logics/doctype/process_card/process_card.py` and Process Card Job; shift/assignment/closeout controller validation | Implemented |
| Output | Job Card Time Log, completed quantity | `api/job_card_time_log.py` declaration/correction/confirmation; `customs/job_card.py` protects rows; `hooks.py` registers validate hooks | Implemented |
| Material/FG | Material Request, Stock Entry, stock ledger | `api/stock_entry.py`, `customs/stock_entry.py`, `overrides/stock_entry.py`, scanner API; receipt locks/allocations | Partly historically verified |
| QA | Quality Inspection and Reading | `customs/process_card_transactions.py` validate hook; custom fields in `fixtures/custom_field.json` | Implemented, readings unverified |
| Downtime/maintenance | Downtime Entry, Asset Repair | same transaction hooks; separate interval and repair records | Partly historically verified |
| Reporting | Work Order operations, Job Card time | `api/process_card_services.py` summary/history; `api/process_card_workbench.py` SOPH calculation | Implemented |
| Workforce | Employee; HRMS Attendance separate | participation fields and validation on Time Logs; no PCR payroll adapter found | Partial |
| UI | Standard forms | `public/js/job_card.js`, `public/js/process_card.js`, `public/js/quality_inspection.js`; Workbench page and Floor Navigator are convenience entry points | Standard paths exist, full role acceptance pending |

`hooks.py` registers Job Card, Stock Entry, Quality Inspection, Downtime Entry and Asset Repair validation; Job Card controller override is `overrides/job_card.py`. Thus the linked-record validators apply to ordinary document saves and document REST writes. Whitelisted output APIs additionally enforce permissions, record locking, revision checks and operation bounds. Direct SQL or privileged server scripts are outside normal form/API guarantees. Unlinked native QA/downtime/repair records are not subject to Process Card context checks; policy must specify whether linkage is mandatory.

## Findings

| ID | Type; evidence | PM IDs | Finding and consequence | Recommended action |
|---|---|---|---|---|
| MF01 | **Confirmed source defect/design conflict; S** | PM05, PM11, PM15, PM41 | ERPNext `JobCard.validate_time_logs` sums `time_in_mins` for **every** Time Log row into `total_time_in_mins` (`../erpnext/erpnext/manufacturing/doctype/job_card/job_card.py:308-342`). Output and participation rows share the table. Concurrent employee and machine intervals can sum multiple times. User reports 1,440 for a 480-minute interval, but this specific record is not D-verified. | Establish MD17, reproduce with disposable data and fix semantic aggregation without losing native completion/cost. |
| MF02 | **Confirmed propagation path; S** | PM41 | ERPNext `get_current_operation_data` sums submitted Job Card `total_time_in_mins`; `update_work_order_data` sets operation `actual_operation_time`; WO `calculate_operating_cost` multiplies it by workstation hour rate. Hence inflated time **can affect actual operation time and cost** after Job Card submission. For WO24, submitted state/rate and monetary impact are unknown. Manufacturing efficiency reports using these fields may inherit error; no payroll calculation from this field was found. | Verify submit state and rate; compare expected machine/employee hours, cost and efficiency on test site. |
| MF03 | **Confirmed missing functionality; S** | PM16 | SOPH resolver uses saved Work Order Operation then BOM fallback, but no Time Log rate snapshot. Historical calculated run hours can drift. | Approve rate/UOM policy; snapshot without rewriting prior rows. |
| MF04 | **Confirmed missing integration; S** | PM14, PM32 | MCA reference is text; no requiredness rule or piece-rate payroll posting/duplicate entitlement protection was found in inspected manufacturing path. | Approve MD11/12, then implement isolated payroll integration. |
| MF05 | **Confirmed missing master relationship; S** | PM21, PM22 | Asset Repair carries Asset and Workstation but no verified authoritative mapping. | Define plant machine/asset master mapping. |
| MF06 | **Confirmed policy gap; S** | PM19, PM26, PM43 | QA rejected quantities are separate from production rejects; receipt allocator uses confirmed good output. QA rejections do not automatically revoke receipt eligibility. | Approve reject disposition, timing, scrap and ledger handling before automation. |
| MF07 | **Suspected risk; S/H** | PM33, PM34 | MVP acceptance used development data and notes no full non-Administrator role matrix. Permissions vary by native DocType and site user permissions. | Run role-specific Desk/API acceptance, including direct document access. |
| MF08 | **Suspected risk; S** | PM05, PM09, PM41 | Native Job Card overlap checks and shared Time Log table may reject simultaneous employee/output intervals or allow additive time that is not machine time. | Execute two-employee 480-minute boundary test. |
| MF09 | **Evidence gap; H** | PM17, PM18, PM24, PM25, PM34 | Historical MAT-QA-2026-00001 had no reading rows; approval was unverified. Status may have changed. | Inspect read-only; run full standard-form acceptance. |
| MF10 | **Evidence gap; S/H** | PM36, PM34 | Separate Extrusion/Forming WO, roll production/consumption, Thermoforming/Cutting/Packing and all four plants are not covered by one verified end-to-end trace. | Build company/plant/product matrix and execute. |
| MF11 | **Suspected risk; S** | PM27, PM28, PM42 | Existing receipt code flags historical allocations missing evidence for reconciliation. | Inventory legacy receipts and test correction/cancellation boundary. |
| MF12 | **Evidence gap; H** | PM03, PM04, PM31 | WO21/22 historic records cover a material request, transfer and history extension, but complete Sales Order-to-payroll trace is absent. | Trace each native document and accounting entry. |

## Specific scenario

User-supplied WO `MFG-WO-2026-00024`, Job Card `PO-JOB00032`, Process Card `PC-2026-00015`: declared 2,000; confirmed 0; transferred 3,000; two PCR employees; 480-minute reporting period; native total 1,440. This is **not current DB evidence**. Since confirmed is zero, declared output should not advance native completed quantity or FG eligibility. Material transfer is WIP movement, not FG production. `1,440 = 3 × 480` is consistent with one output interval plus two participation intervals, but individual row timestamps must be read to establish causation. On current source, submitted Job Cards propagate total time into WO operation time and cost. Payroll impact is not demonstrated; no automatic PCR posting is established. Scheduled hours, downtime, calculated SOPH run hours, labor hours, availability and production efficiency must be kept as distinct measures.

## Dependency order

1. Read-only inspect WO23/24 and linked rows, operations, rates, costs, Stock Entries and ledger effects.
2. Resolve MD17 and fix/test native time and cost accounting; preserve quantity confirmation.
3. Resolve QA disposition and MCA/PCR policy; implement linked validations and payroll protection.
4. Add SOPH snapshot and plant/Asset master policy.
5. Run complete standard-form and API matrix by role/company/plant, then align Workbench and deployment gates.

Historical references: `../manufacturing_process_card_mvp.md`, `../manufacturing_customizations_summary.md`, `../process_card_foundation.md`, `../process_card_output_existing_flow.md`, `../process_card_output_workbench.md`, `../process_card_workbench_task07.md`, `../process_card_workbench_task08.md`, `../process_card_workbench_ui_recovery.md`, `../production_floor_workbench.md`, `../stock_entry_job_card_fetch_plan.md`. Earlier Workbench zero-native-quantity guidance is superseded by the MVP confirmation step; its proposed new output DocType is outside this task's approved scope.
