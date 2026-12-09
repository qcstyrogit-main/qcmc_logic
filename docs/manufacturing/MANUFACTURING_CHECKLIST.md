# Manufacturing master checklist

Statuses: NOT STARTED, IMPLEMENTED, PARTIAL, VERIFIED, BLOCKED, DECISION REQUIRED, DEFERRED. VERIFIED evidence here may be historical and is identified as such; current site verification remains required. Priorities P0 critical, P1 next, P2 later. PM IDs never change. New gaps begin PM41.

| ID | Requirement | Status | Priority | Dependencies | Implementation reference | Acceptance evidence | Remaining work / next action |
|---|---|---|---|---|---|---|---|
| PM01 | Process Card creation and shift context | VERIFIED | P1 | MD01–MD10, relevant upstream records | `Process Card controller` | historical WO21/22 shift records | role/site test |
| PM02 | Work Order and Job Card assignment | VERIFIED | P1 | MD01–MD10, relevant upstream records | `Process Card controller` | historical WO21/22 | role/site test |
| PM03 | Job Card Material Request | PARTIAL | P1 | MD01–MD10, relevant upstream records | `stock_entry API, history` | WO21 MR historical | standard-form coverage |
| PM04 | Material Transfer for Manufacture | VERIFIED | P1 | MD01–MD10, relevant upstream records | `stock_entry/scanner APIs` | WO21 transfer historical | role test |
| PM05 | Standard Job Card output declaration | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records | `api/job_card_time_log.py` | source | Desk/API test |
| PM06 | Output correction and audit trail | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records | `api/job_card_time_log.py` | source | revision test |
| PM07 | Production output confirmation | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records | `api/job_card_time_log.py` | source | quantity and time test |
| PM08 | Upstream/downstream quantity validation | VERIFIED | P0 | MD01–MD10, relevant upstream records | `api/job_card_time_log.py` | WO21 negative historical | boundary test |
| PM09 | Multiple reporting intervals | VERIFIED | P1 | MD01–MD10, relevant upstream records | `api/job_card_time_log.py` | WO21 QC-3 historical | cost test |
| PM10 | Multiple shifts and successive Job Cards | VERIFIED | P1 | MD01–MD10, relevant upstream records | `api/work_order_job_card.py` | WO22 historical | role test |
| PM11 | Employee participation and manpower | PARTIAL | P0 | MD01–MD10, relevant upstream records | `customs/process_card_transactions.py` | transfer historical | time aggregation fix |
| PM12 | Employee transfers between operations | VERIFIED | P1 | MD01–MD10, relevant upstream records | `customs/process_card_transactions.py` | HR-EMP-00624 historical | role test |
| PM13 | Daily Rate and Piece Rate classification | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records | `customs/process_card_transactions.py` | source | payroll policy |
| PM14 | MCA approval requirement | DECISION REQUIRED | P1 | MD11–MD17 policy | `qcmc_mca_approval_reference field` | none | approve policy |
| PM15 | SOPH and calculated run hours | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records | `api/process_card_workbench.py` | source | cross-interface test |
| PM16 | Historical SOPH snapshot | NOT STARTED | P1 | MD01–MD10, relevant upstream records | `none` | none | decide rate and migration |
| PM17 | In-process Quality Inspection | PARTIAL | P1 | MD01–MD10, relevant upstream records | `customs/process_card_transactions.py` | MAT-QA interval historical | reading test |
| PM18 | QA product weight and measurement UOM | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records | `QI fixture/summary` | source | live reading test |
| PM19 | QA rejects and rejection reasons | PARTIAL | P0 | MD01–MD10, relevant upstream records | `QI validation/fixture` | source | disposition decision |
| PM20 | Production downtime recording | VERIFIED | P1 | MD01–MD10, relevant upstream records | `Downtime hook` | DT-00001 historical | role test |
| PM21 | Breakdown and Asset Repair | VERIFIED | P1 | MD01–MD10, relevant upstream records | `Asset Repair hook` | ACC-ASR-2026-00001 historical | role test |
| PM22 | Machine and Asset relationship | DECISION REQUIRED | P1 | MD11–MD17 policy | `Asset Repair qcmc_workstation` | none | mapping policy |
| PM23 | Consolidated Shift Summary | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records | `api/process_card_services.py` | source | role tests |
| PM24 | Process Card shift closeout | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records | `Process Card controller` | source | Desk/API test |
| PM25 | Process Card approval | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records | `Process Card controller` | source; live unverified | manager test |
| PM26 | Manufacture Stock Entry from Job Card | VERIFIED | P0 | MD01–MD10, relevant upstream records | `api/stock_entry.py` | WO21/22 historical | role test |
| PM27 | Partial FG receipts and output allocation | VERIFIED | P0 | MD01–MD10, relevant upstream records | `customs/stock_entry.py` | QC-3 historical | boundary test |
| PM28 | Receipt cancellation and quantity reversal | VERIFIED | P0 | MD01–MD10, relevant upstream records | `customs/stock_entry.py` | QC-2/QC-4 historical | account test |
| PM29 | Duplicate and concurrent receipt prevention | VERIFIED | P0 | MD01–MD10, relevant upstream records | `customs/stock_entry.py` | WO22 concurrent historical | repeat API test |
| PM30 | Warehouse scanner receiving integration | VERIFIED | P1 | MD01–MD10, relevant upstream records | `scanner API` | QC-14/15 historical | warehouse-role test |
| PM31 | Work Order Manufacturing History | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records | `api/process_card_services.py` | source; Node 35 pass | permission test |
| PM32 | Piece Rate payroll integration | NOT STARTED | P0 | MD01–MD10, relevant upstream records | `none identified` | none | approve policy/design |
| PM33 | Department-specific roles and permissions | PARTIAL | P0 | MD01–MD10, relevant upstream records | `permissions/hooks` | source only | role matrix execution |
| PM34 | Full standard-form end-to-end acceptance | PARTIAL | P0 | PM05–PM08, PM11, PM26–PM29 | `MVP walkthrough` | WO21/22 partial | complete matrix |
| PM35 | Backend automated regression tests | PARTIAL | P0 | PM05–PM08, PM11, PM26–PM29 | `tests/test_process_card_*.py` | files; Python unrun | run disposable site |
| PM36 | QC and Multiplast manufacturing variations | DECISION REQUIRED | P1 | MD11–MD17 policy | `config/fixtures` | none | plant workshops |
| PM37 | Production Floor Navigator | IMPLEMENTED | P2 | PM05–PM08, PM11, PM26–PM29 | `api/production_floor_workbench.py` | source | defer until backend |
| PM38 | Process Card Mobile/Batch Workbench | IMPLEMENTED | P2 | PM05–PM08, PM11, PM26–PM29 | `Workbench page/API` | historical Node 35 pass | defer until backend |
| PM39 | Workbench alignment with final backend | DEFERRED | P2 | PM05–PM08, PM11, PM26–PM29 | `Workbench page/API` | none | after backend |
| PM40 | Final deployment readiness | BLOCKED | P0 | PM05–PM08, PM11, PM26–PM29 | `all above` | none | close P0 gates |

## Newly discovered gaps

| ID | Requirement | Status | Priority | Dependencies | Implementation reference | Acceptance evidence | Remaining work / next action |
|---|---|---|---|---|---|---|---|
| PM41 | Separate machine and labor time for native operation cost and efficiency | PARTIAL | P0 | MD17 | ERPNext Job Card `validate_time_logs`, `update_work_order_data` | source; user scenario unverified | Reproduce and implement approved compatible calculation |
| PM42 | Reconcile legacy/native Time Logs and historical receipt allocations | PARTIAL | P1 | PM05–PM08, PM27 | `customs/stock_entry.py` | source notes | Inventory existing records read-only; define repair procedure |
| PM43 | Explicit rejects, scrap and process-loss accounting/disposition | DECISION REQUIRED | P0 | MD13 | QI and output fields | none | Approve eligibility and accounting policy |
| PM44 | Review and activate sampled legacy production standards (10 QC/10 MC) | PARTIAL | P1 | PM36, MD15, MD17; production engineering approval | `LEGACY_STANDARD_SAMPLE_2026-12-07.md` | 20 inactive draft BOMs verified on `erp.qcstyro.local` 2026-12-07 | Validate materials, stages, machines, rates, costs and semi-finished handling before submitting or defaulting |
| PM45 | Validate source roll code, yield and cutter-rate computation on sampled BOMs | PARTIAL | P0 | PM44, MD15, MD19, MD20 | `customs/bom_roll_required_kg.py`, `customs/bom_soph.py`, `public/js/bom.js` | eight exact roll rows and KG values verified 2026-12-07 | Approve six QC yields and missing roll master details; fix CUTTING rate handling before activation |
| PM46 | Reconcile PFTT510 legacy Job Order and ERPNext Work Order quantities/times | PARTIAL | P0 | PM41, PM44, PM45, MD21, MD22 | `LEGACY_JOB_ORDER_COMPARISON_PFTT510.md` | draft WO MFG-WO-2026-00025 created and read-back verified 2026-12-07 | Resolve 132.4271 kg roll gap, cutter-time calculation and cost/warehouse setup; repeat with controlled BOM revision |
