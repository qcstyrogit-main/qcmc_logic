# EDI transfer execution checklist — active worklist
Effective 2026-12-09. User decision: EDI is a temporary transfer/synchronization layer, not a rewrite of ARIS/ARISMC business rules. This is the active execution backlog; historical EDI_MASTER_CHECKLIST.md (40 IDs) and EDI_SALES_TO_COLLECTION_CHECKLIST.md (STC01–26) remain evidence/reference, not the sequence of active work. Do not count overlapping tasks or present legacy-trigger emulation as remaining EDI implementation.

## A. Actual EDI implementation — work in this order
| ID | Deliverable | Current evidence | Remaining transfer work |
|---|---|---|---|
| T01 | Sales Order actual-table INSERT/UPDATE | Differential and same-rate duplicate consolidation installed both; MC 18→14 preview passed; cent-rounding fixed MC26-04833; QC regression passed | Downstream amendments and R02 native DML acceptance; mixed-rate/unit exception remains review-only. |
| T02 | Delivery Receipt actual-table INSERT/UPDATE | Differential and duplicate item/lot consolidation installed both; MC 3→2 preview passed, QC regression passed | Deletion restricted to submitted undelivered DR; downstream amendments and R02 acceptance; mixed-rate/unit exception remains review-only. |
| T03 | Sales Invoice actual-table INSERT/UPDATE | Differential and same-rate duplicate consolidation installed both; MC 3→2 preview passed, QC regression passed | DR correspondence/downstream amendment, remaining MC receipt ownership UPDATE compatibility and R02 acceptance; mixed-rate/unit exception remains review-only. |
| T04 | Payment Entry / OR actual-table INSERT/UPDATE | Cash, partial, CWT, collection discount and PDC staging accepted both; cash candidates both, QC cheque candidate; live reference/PLE preview both, three real allocation matches | QC cash route and SI UPDATE ownership guards resolved; QC cheque SI UPDATE compatibility resolved; MC cash route/ownership ALTER blocked, MC cheque deployment and approved receiving-account map pending; multi-reference/overpayment route or reject, tracked changes and native acceptance. No manual SI paid/PDC/CWT writes. |
| T05 | Amount-only Credit Memo actual-table INSERT/UPDATE | Live insert and tracked cancellation candidates both | Both CM writers accept updated owned SI; non-cancellation changes and application records from source; native acceptance. |
| T06 | Physical Sales Return actual-table INSERT/UPDATE | QC live candidate compiled; normal SI rejected; MC corrected source saved, deployment blocked | MC deployment/grade source, duplicate-return consolidation deployment blocked, positive native acceptance, tracked changes/application rows; cancellation candidate both (MC return-route correction blocked). |
| T07 | Debit Memo and credit application | DM candidate and live CM/SR application preview installed both; negative preview passed, no submitted return/DM or applied-credit PLE found | Confirm actual DM source/account and applied-credit timing/balance evidence, then implement application writer; no subsidiary recalculation. |
| T08 | Warehouse/customer/item/payment routing | Head-office pilots plus 68 exact historical invoice matches supporting six provincial routes; repeatable evidence report both | Verify SO/DR/OR route rules and unmatched provinces, approve route settings; no automatic adoption of existing records. Grade/account mapping remains. |
| T09 | Consolidated synchronization and change detection | Dispatcher, durable queue intake/checkpoint and retry/backoff runner installed both; 66 intake preview, empty runner passed | Persistent and populated queue acceptance (fixture alteration blocked), old review reopening, clock/late-change handling, gated posting and scheduling. |
| T10 | Operational reconciliation | Window and field-level SO/DR/SI reconciliation installed both; six detail invocations, actual PC/PCS and OLD/- review findings, rounded SO total comparison | Positive tracked-row acceptance, schedule/receivable detail reconciliation; never repair native balances. |

## B. Native legacy responsibilities — removed from active EDI implementation
| ID | Native responsibility | EDI boundary |
|---|---|---|
| N01 | SO delivered/transferred quantities and warehouse stock effects | Send correct DR/SO links and status; do not manually update nqtydel/nwtqty or inventory balance. |
| N02 | Invoice/header totals and subsidiary updates | Supply correct initial values and native detail rows in correct order; no parallel calculation writes. |
| N03 | OR applications, paid/PDC/CWT and instrument applied totals | Send correct OR header/instrument/application values, classification and status; native triggers own balance effects. |
| N04 | DM/CM and Sales Return subsidiary/application balances and inventory effects | Send correct memo/return header, details, application links, quantities and status. |
| N05 | Reversal on cancellation | Set owned active record to CANCELLED exactly once; cancel owned generated discount CM after OR in same transaction; preserve audit rows. Native trigger reverses balances. |
| N06 | Existing cheque maturity, clearing and bounce rules/jobs | Retain legacy mechanism; if source records explicit status changes, map approved status update once. Do not create a second maturity/bounce engine. |
| N07 | Further complete trigger-definition investigation and staging-only emulation of all edge cases | Stop expanding replicas. Only inspect native contract when necessary for field initialization, ordering, execution identity or a reconciliation discrepancy. |

Native ownership is not a claim that every effect is tested. B01/B05/B07 legacy investigation, D05 accounting/inventory parity, and trigger-specific portions of B03/B08/C07/STC08/STC10/STC17/STC18/STC19/STC23/STC24 are removed from the active transfer backlog; source mapping and record status/linking portions remain under T01–T08. Existing staging evidence is retained. No triggers disabled, rewritten or duplicated.

## C. Rollout/readiness — separate from writer development
| ID | Gate | Status |
|---|---|---|
| R01 | Dedicated approved non-exempt SQL execution identity | Pending. Current QCEDSA0\eryk and existing disabled staging job owner are exempt from some native triggers. |
| R02 | Controlled native-trigger integration acceptance | Pending. Representative insert/update/cancel/replay for both companies in isolated test copy or expressly authorized rollback test, confirm mapped rows and post-DML outcomes. No exhaustive reimplementation of native rules. |
| R03 | SQL Agent scheduling, monitoring, retry and production approval | Pending. Keep live settings/jobs disabled until explicit go-live approval. |

## D. Approved exclusions
Intercompany collection OR08, counter sales CA, invoice-time discounts SI01/SI02 and provincial automatic depletion remain deferred. Do not infer that ordinary provincial document transfer is deferred; it needs verified route mapping. Printable schedule report C09 independent. No ERP helper doctypes, no whole-document delete/reinsert. User approved 2026-12-10 individual removed detail DELETE under owned document, prior snapshot validation, stable keys, permitted native lifecycle and single-row DML; preserve unchanged rows. Do not modify unowned pre-existing legacy records; use source ownership and safe exact delta updates. ERPNext submitted-document amendment/cancellation is mapped as its native lifecycle, not arbitrary rewriting of a posted invoice.

## Progress reporting
Historical strict metric 17/40 (42.5%) retained as archival comparison only, not the new worklist denominator. Positive two-company staging document coverage: 10/13 (76.9%), not production readiness. T01–T10 active deliverables: all 10 have partial evidence; none yet fully production-implementation accepted across both companies. Do not label native-owned items as open EDI tasks or manufacture a weighted completion percentage. Report T01–T10 by concrete evidence and count them complete only when transfer implementation is complete; report R01–R03 independently. No live posting authorized. QC cash routing guard resolved; MC cash routing and cheque/SR deployments remain genuine transfer blockers, not trigger-related tasks. Mixed-price/unit duplicate rows are review exceptions by user decision, not planned enhancement.
