# Sales-to-Collection EDI — overarching master checklist
Updated 2026-12-07. Scope: ERPNext v16 to ARIS (QC) and ARISMC (MC). This is the umbrella checklist; EDI_MASTER_CHECKLIST.md retains its original 40 receivable IDs and EDI_ACCEPTANCE_TESTS.md retains scenario IDs. Do not sum these overlapping checklists or infer production readiness from task counts.

Status definitions: Implemented = object/code exists; Staging passed = documented acceptance evidence; Partial = incomplete coverage; Blocked = explicit prerequisite; Pending = not proven/implemented; Deferred = approved exclusion. Historical SO evidence requires final regression; no live posting approval.

| ID | Requirement / acceptance gate | QC | MC |
|---|---|---|---|
| STC01 | SQL 2008-compatible linked source and company routing | Implemented | Implemented |
| STC02 | SO header/detail/schedule staging and customer/item mapping | Pilot implemented | Pilot implemented |
| STC03 | Native SO approval date, immutable other instructions, workflow eligibility | Partial; regression needed | Partial; regression needed |
| STC04 | Persistent schedule ID, split schedules, amendments and cancellation | Partial; regression needed | Partial; regression needed |
| STC05 | Warehouse and provincial routing, MULTI SO FG-MC1 | Partial | Partial; FG-MC1 rule established |
| STC06 | SO snapshots, batch retries and controlled INSERT/UPDATE | Completed order catch-up passed | Completed order refresh passed; final batch regression pending |
| STC07 | DN staging header/detail, DR number and SO schedule references | Staging passed in cash chain | Staging passed in OR06 cash chain |
| STC08 | DN cancellation/replacement, nqtydel reconciliation and nwtqty branch transfers | Partial | Partial |
| STC09 | SI staging and DR/SO linkage, CH invoice MVP | Staging passed in cash chain | Staging passed in OR06 cash chain |
| STC10 | VAT-inclusive, zero-rated/non-VAT and company-specific SI parity | Partial | Partial |
| STC11 | Counter sales CA and invoice discounts SI01/SI02 | Deferred | Deferred |
| STC12 | Nine receivable staging tables and unique keys | Implemented | Implemented |
| STC13 | Company number reservation, stable mapping, exact replay | QC replay and number rollback passed | Number rollback and OR06 receipt replay passed |
| STC14 | Full cash OR01/OR06 | Staging passed | Staging passed |
| STC15 | Partial and subsequent cash/CWT OR02/OR03/OR07 | Staging passed | Partial/subsequent and combined CWT/discount staging passed |
| STC16 | Collection discount OR04, separate CM and negative OR application | Staging passed | Combined CWT/discount staging and cancellation passed |
| STC17 | PDC OR05, bank mapping, C/D/G/B lifecycle | Partial — positive PDC staging and synthetic lifecycle rollback passed | Partial — positive PDC INSERT/SKIP and maturity preview passed; synthetic lifecycle rollback previously passed |
| STC18 | Whole Payment Entry cancellation OR09: native reversal and EDI-owned CM cancellation, idempotent | QC full cash CANCEL/SKIP passed; native acceptance pending | MC full cash and combined subsequent CWT/discount CANCEL/SKIP passed; native acceptance pending |
| STC19 | Physical return SR01, grade, original DN/SI, inventory and receivable parity | QC Hold staging passed | MC1 linked physical return INSERT/SKIP passed with explicit test grade; production grade source pending |
| STC20 | Amount-only CM01 and general debit memo, no inventory effects | CM01 passed; DM journal candidate installed, positive source blocked; application preview passed | CM01 passed; DM journal candidate installed, positive source blocked; application preview passed |
| STC21 | Intercompany OR08 and provincial auto-depletion | Deferred | Deferred |
| STC22 | Combined CWT/discount, multi-invoice, negative cases and atomic rollback | Partial | Pending |
| STC23 | Reconciliation of source, staging, GL/PLE, inventory and legacy subsidiary | Existing balances MATCH; fresh cash INSERT and full cash cancellation passed; broader reversal pending | Existing balances MATCH including PDC; fresh cash INSERT and full cash cancellation passed; broader reversal pending |
| STC24 | Native triggers authoritative; no duplicated subsidiary/inventory logic in live writer; non-exempt identity | SI/cash/CM/cheque candidates installed, disabled; receipt routing and native acceptance pending | SI/cash/CM candidates installed, disabled; cheque deployment blocked; native acceptance pending |
| STC25 | SQL Agent scheduling, retry, snapshots and operational monitoring | Read-only production queue preview passed; staging job disabled, exempt owner; dispatch/identity pending | Read-only production queue preview passed; dispatch/identity pending |
| STC26 | Final two-company regression and controlled production rollout approval | Pending | Pending |

## Current active execution scope
2026-12-09 scope clarification: EDI_TRANSFER_EXECUTION_CHECKLIST.md is the active ordered execution backlog (T01–T10). Native trigger effects N01–N07 are legacy-owned, not open EDI development work. Rollout gates R01–R03 are separate. Implement source-based owned INSERT/UPDATE/status cancellation with correct native field initialization/order, stable mappings, snapshots and duplicate prevention. Do not expand manual trigger replicas or investigate unrelated native edge cases. Retain native verification as a representative integration readiness check, not a parallel implementation. Preserve historical checklist IDs and prior evidence; 17/40 is archival and 10/13 is staging coverage only. No live activation without approval.

## Historical critical path (superseded by active execution checklist)
OR06 passed staging: SO 26-00044-1, schedule 6jkt23l2na, DN MAT-DN-2026-00278/EDIMC44, SI ACC-SINV-2026-00030/ESIMC44, PE ACC-REC-2026-00008/MOR0000001. Existing Create Delivery Note Details finalizes Sales; Submit for Delivery then Tag To Active/Confirm and Submit posts DN. OR07 passed staging against remaining 4000 EFB10: EDIMC45 / ESIMC45 / ACC-REC-2026-00009 / MOR0000002. Preserve both paid fixtures. Work on independent OR05/OR09/SR01/CM01 if blocked. See EDI_CURRENT_STATE.md for details.
Preserve the 17/40 receivable completion metric until acceptance evidence warrants change. Four QC and two MC receipt scenarios passed staging. No production activation authorized.

## Scope boundaries
C09 printable Delivery Schedule report is independent ERP work, not an EDI synchronization requirement; avoid duplicating T_DelSched/T_DelStatus. No ERP EDI helper DocTypes/flags. Preserve legacy triggers and native approvals. All writes require approved scope; staging acceptance does not authorize live financial posting.
