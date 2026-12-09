# EDI transfer execution checklist — active worklist
Effective 2026-12-09. User decision: EDI is a temporary transfer/synchronization layer, not a rewrite of ARIS/ARISMC business rules. This is the active execution backlog; historical EDI_MASTER_CHECKLIST.md (40 IDs) and EDI_SALES_TO_COLLECTION_CHECKLIST.md (STC01–26) remain evidence/reference, not the sequence of active work. Do not count overlapping tasks or present legacy-trigger emulation as remaining EDI implementation.

## A. Actual EDI implementation — work in this order
| ID | Deliverable | Current evidence | Remaining transfer work |
|---|---|---|---|
| T01 | Sales Order actual-table INSERT/UPDATE | Automated owned live candidates installed both; production previews passed both | Native acceptance; stable split/date/item-key mapping and downstream amendments pending. Cancellation candidate both. |
| T02 | Delivery Receipt actual-table INSERT/UPDATE | Automated owned live candidates installed both; QC schedule-linked preview passed; MC draft rejected | MC positive preview when submitted source available, changed keys/amendments and native acceptance. Cancellation candidate both. |
| T03 | Sales Invoice actual-table INSERT/UPDATE | Live insert candidates both; QC preview passed; tracked cancellation candidate both | Supported non-cancellation change/amendment path and native acceptance. |
| T04 | Payment Entry / OR actual-table INSERT/UPDATE | Cash, partial, CWT, collection discount and PDC staging accepted both; cash candidates both, QC cheque candidate | Complete source routing guard, MC cheque deployment, approved payment/GL maps, source-supported application rows, multiple references/overpayment explicitly route or reject, tracked updates, whole-document cancellation including owned discount CM. No manual SI paid/PDC/CWT writes. |
| T05 | Amount-only Credit Memo actual-table INSERT/UPDATE | Live insert and tracked cancellation candidates both | Non-cancellation changes and application records from source; native acceptance. |
| T06 | Physical Sales Return actual-table INSERT/UPDATE | QC live candidate compiled; normal SI rejected; MC corrected source saved, deployment blocked | MC deployment/grade source, positive native acceptance, tracked changes/application rows; cancellation candidate both (MC return-route correction blocked). |
| T07 | Debit Memo and credit application | DM candidate and CM/SR preview both; positive source not established | Confirm actual DM source/account mappings and representative applied-credit PLE; write mapped DM/CM/SR application records; no subsidiary recalculation. |
| T08 | Warehouse/customer/item/payment routing | Head-office pilot routes established; provincial auto-depletion deferred | Validate explicit warehouse codes per approved routes incl provincial where applicable; do not assume head-office mapping. Grade/account decisions are data mapping, not triggers. |
| T09 | Consolidated synchronization and change detection | Production queue read-only preview passed both | Dependency-ordered dispatch, durable snapshot/status/ownership, retry/error logging, no duplicate action, cancellation detection, bounded windows and safe checkpoints. |
| T10 | Operational reconciliation | Staging evidence and queue preview exist | Read-only source vs transferred rows/status/totals/missing dependencies/duplicate keys; report native result discrepancies, never repair balances by EDI. |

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
Intercompany collection OR08, counter sales CA, invoice-time discounts SI01/SI02 and provincial automatic depletion remain deferred. Do not infer that ordinary provincial document transfer is deferred; it needs verified route mapping. Printable schedule report C09 independent. No ERP helper doctypes, no live delete/reinsert. Do not modify unowned pre-existing legacy records; use source ownership and safe exact delta updates. ERPNext submitted-document amendment/cancellation is mapped as its native lifecycle, not arbitrary rewriting of a posted invoice.

## Progress reporting
Historical strict metric 17/40 (42.5%) retained as archival comparison only, not the new worklist denominator. Positive two-company staging document coverage: 10/13 (76.9%), not production readiness. T01–T10 active deliverables: all 10 have partial evidence; none yet fully production-implementation accepted across both companies. Do not label native-owned items as open EDI tasks or manufacture a weighted completion percentage. Report T01–T10 by concrete evidence and count them complete only when transfer implementation is complete; report R01–R03 independently. No live posting authorized. Known cash routing guard and MC cheque deployment tool blocks remain real transfer blockers, not trigger-related tasks.
