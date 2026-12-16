# Manufacturing master checklist

Statuses: NOT STARTED, IMPLEMENTED, PARTIAL, VERIFIED, BLOCKED, DECISION REQUIRED, DEFERRED. VERIFIED evidence here may be historical and is identified as such; current site verification remains required. Priorities P0 critical, P1 next, P2 later. PM IDs never change. New gaps begin PM41.

| ID | Requirement | Status | Priority | Dependencies | Implementation reference | Acceptance evidence | Remaining work / next action |
|---|---|---|---|---|---|---|---|
| PM01 | Process Card creation and shift context | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | historical WO21/22 shift records | role/site test |
| PM02 | Work Order and Job Card assignment | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | historical WO21/22 | role/site test |
| PM03 | Job Card Material Request | PARTIAL | P1 | MD01–MD10, relevant upstream records |  | WO21 MR historical | standard-form coverage |
| PM04 | Material Transfer for Manufacture | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | WO21 transfer historical | role test |
| PM05 | Standard Job Card output declaration | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records |  | source | Desk/API test |
| PM06 | Output correction and audit trail | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records |  | source | revision test |
| PM07 | Production output confirmation | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records |  | source | quantity and time test |
| PM08 | Upstream/downstream quantity validation | VERIFIED | P0 | MD01–MD10, relevant upstream records |  | WO21 negative historical | boundary test |
| PM09 | Multiple reporting intervals | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | WO21 QC-3 historical | cost test |
| PM10 | Multiple shifts and successive Job Cards | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | WO22 historical | role test |
| PM11 | Employee participation and manpower | PARTIAL | P0 | MD01–MD10, relevant upstream records |  | transfer historical | time aggregation fix |
| PM12 | Employee transfers between operations | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | HR-EMP-00624 historical | role test |
| PM13 | Daily Rate and Piece Rate classification | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records |  | source | payroll policy |
| PM14 | MCA approval requirement | DECISION REQUIRED | P1 | MD11–MD17 policy |  | none | approve policy |
| PM15 | SOPH and calculated run hours | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records |  | source | cross-interface test |
| PM16 | Historical SOPH snapshot | NOT STARTED | P1 | MD01–MD10, relevant upstream records |  | none | decide rate and migration |
| PM17 | In-process Quality Inspection | PARTIAL | P1 | MD01–MD10, relevant upstream records |  | MAT-QA interval historical | reading test |
| PM18 | QA product weight and measurement UOM | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records |  | source | live reading test |
| PM19 | QA rejects and rejection reasons | PARTIAL | P0 | MD01–MD10, relevant upstream records |  | source | disposition decision |
| PM20 | Production downtime recording | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | DT-00001 historical | role test |
| PM21 | Breakdown and Asset Repair | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | ACC-ASR-2026-00001 historical | role test |
| PM22 | Machine and Asset relationship | DECISION REQUIRED | P1 | MD11–MD17 policy |  | none | mapping policy |
| PM23 | Consolidated Shift Summary | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records |  | source | role tests |
| PM24 | Process Card shift closeout | IMPLEMENTED | P0 | MD01–MD10, relevant upstream records |  | source | Desk/API test |
| PM25 | Process Card approval | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records |  | source; live unverified | manager test |
| PM26 | Manufacture Stock Entry from Job Card | VERIFIED | P0 | MD01–MD10, relevant upstream records |  | WO21/22 historical | role test |
| PM27 | Partial FG receipts and output allocation | VERIFIED | P0 | MD01–MD10, relevant upstream records |  | QC-3 historical | boundary test |
| PM28 | Receipt cancellation and quantity reversal | VERIFIED | P0 | MD01–MD10, relevant upstream records |  | QC-2/QC-4 historical | account test |
| PM29 | Duplicate and concurrent receipt prevention | VERIFIED | P0 | MD01–MD10, relevant upstream records |  | WO22 concurrent historical | repeat API test |
| PM30 | Warehouse scanner receiving integration | VERIFIED | P1 | MD01–MD10, relevant upstream records |  | QC-14/15 historical | warehouse-role test |
| PM31 | Work Order Manufacturing History | IMPLEMENTED | P1 | MD01–MD10, relevant upstream records |  | source; Node 35 pass | permission test |
| PM32 | Piece Rate payroll integration | NOT STARTED | P0 | MD01–MD10, relevant upstream records |  | none | approve policy/design |
| PM33 | Department-specific roles and permissions | PARTIAL | P0 | MD01–MD10, relevant upstream records |  | source only | role matrix execution |
| PM34 | Full standard-form end-to-end acceptance | PARTIAL | P0 | PM05–PM08, PM11, PM26–PM29 |  | WO21/22 partial | complete matrix |
| PM35 | Backend automated regression tests | PARTIAL | P0 | PM05–PM08, PM11, PM26–PM29 |  | files; Python unrun | run disposable site |
| PM36 | QC and Multiplast manufacturing variations | DECISION REQUIRED | P1 | MD11–MD17 policy |  | none | plant workshops |
| PM37 | Production Floor Navigator | IMPLEMENTED | P2 | PM05–PM08, PM11, PM26–PM29 |  | source | defer until backend |
| PM38 | Process Card Mobile/Batch Workbench | IMPLEMENTED | P2 | PM05–PM08, PM11, PM26–PM29 |  | historical Node 35 pass | defer until backend |
| PM39 | Workbench alignment with final backend | DEFERRED | P2 | PM05–PM08, PM11, PM26–PM29 |  | none | after backend |
| PM40 | Final deployment readiness | BLOCKED | P0 | PM05–PM08, PM11, PM26–PM29 |  | none | close P0 gates |

## Newly discovered gaps

| ID | Requirement | Status | Priority | Dependencies | Implementation reference | Acceptance evidence | Remaining work / next action |
|---|---|---|---|---|---|---|---|
| PM41 | Separate machine and labor time for native operation cost and efficiency | PARTIAL | P0 | MD17 | ERPNext Job Card ,  | source; user scenario unverified | Reproduce and implement approved compatible calculation |
| PM42 | Reconcile legacy/native Time Logs and historical receipt allocations | PARTIAL | P1 | PM05–PM08, PM27 |  | source notes | Inventory existing records read-only; define repair procedure |
| PM43 | Explicit rejects, scrap and process-loss accounting/disposition | DECISION REQUIRED | P0 | MD13 | QI and output fields | none | Approve eligibility and accounting policy |
| PM44 | Review and activate sampled legacy production standards (10 QC/10 MC) | PARTIAL | P1 | PM36, MD15, MD17; production engineering approval |  | 20 inactive draft BOMs verified on  2026-12-07 | Validate materials, stages, machines, rates, costs and semi-finished handling before submitting or defaulting |
| PM45 | Validate source roll code, yield and cutter-rate computation on sampled BOMs | PARTIAL | P0 | PM44, MD15, MD19, MD20 | , ,  | eight exact roll rows and KG values verified 2026-12-07 | Approve six QC yields and missing roll master details; fix CUTTING rate handling before activation |
| PM46 | Reconcile PFTT510 legacy Job Order and ERPNext Work Order quantities/times | PARTIAL | P0 | PM41, PM44, PM45, MD21, MD22 |  | draft WO MFG-WO-2026-00025 created and read-back verified 2026-12-07 | Resolve 132.4271 kg roll gap, cutter-time calculation and cost/warehouse setup; repeat with controlled BOM revision |

## PFTT510 focused migration checklist — 2026-12-15
| ID | Status | Next action |
|---|---|---|
| C12 / PM45 | IMPLEMENTED (source) | Verify corrected cutting rate on new BOM and WO |
| C11 / PM46 | IMPLEMENTED (source) | Install fixtures; verify FGT2 basis and 2 RLS on WO |
| C10 / PM46 | IMPLEMENTED (source) | Verify 441.4271 KG saved on WO |
| B08 | PENDING | Create fresh nondefault BOM revision; retain -005; create draft WO after authorized BOM submission |
| B07/B09 | PENDING | Compare all six materials and three operation times; test quantity variation and native/roll regression |
| D01 | PARTIAL | Record acceptance evidence before expanding scope |

Migration contract: LEGACY_BOM_MIGRATION_MAPPING.md. No changes to historical PM IDs; no bulk migration or activation authorized by this checklist.

## 2026-12-15 — User-approved revision (cleanup completed)
Deleted the rejected BOM Item Custom Fields from development site `erp.qcstyro.local` through the Frappe ORM; confirmed absent from fresh runtime metadata and source fixtures. Confirmed `hooks.py` does not reference the abandoned module, then removed the module and its test. Cleared BOM Item and BOM metadata caches. BOM and Work Order fingerprints were unchanged. Preserve the three approved six-decimal precision setters, the cutting SOPH correction in Python and JavaScript, and all existing roll KG, formulation and Work Order computations. Future migration must interpret BP (Big Pack), SP (Standard Pack) and PP (Per Piece) classifications and populate native BOM quantities. Preserve inch-based packing tape consumption using existing quantities and UOM conversions. No replacement fields, calculation hooks or additional encoding requirements. Fresh native BOM/Work Order acceptance remains pending.
