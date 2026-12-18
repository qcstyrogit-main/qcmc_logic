# Provincial Sales Order Material Request and Warehouse Transfer Implementation

## Approved workflow

Submitted provincial Sales Orders generate explicitly quantified, SO-linked Material Transfer requests. The plant fulfills Material Requests through custom Warehouse Transfers; this acceptance run skips Pick Lists at the user’s direction because picking is handled by the existing QR scanner app. Issuance reduces source stock; receipt increases destination stock; customer delivery remains linked to the original Sales Order and Sales Order Item. Native Stock Entry is not used for Warehouse Transfer fulfillment.

## Source status

| Task | Status | Notes |
|---|---|---|
| PWT-01 Sales Order to Material Request | IMPLEMENTED; TRANSACTION ACCEPTED | Added branch-specific Sales Order action, outstanding-demand calculation, source warehouse selection, and server-side request creation with native SO references. |
| PWT-02 Partial Material Request fulfillment | IMPLEMENTED; TRANSACTION ACCEPTED | WT mapping uses stock UOM and remaining stock quantity; closed/cancelled requests are excluded. |
| PWT-03 Exact references and excess validation | IMPLEMENTED; REGRESSION TEST PASSED | Exact item ownership/item/warehouse validation, unique-only legacy matching, current-WT aggregation, MR row locking, and excess guard. Focused tests pass. |
| PWT-04 Receipt and fulfillment monitoring | IMPLEMENTED; TRANSACTION ACCEPTED | MR ordered/received totals derive from submitted WT detail; ambiguous legacy references are logged and not allocated. Native SO delivered quantity remains Delivery Note controlled. |
| PWT-05 End-to-end acceptance | PASSED | Completed Playwright workflow on development: SO , MR , WTs  (600) and  (400), branch receipts, and submitted DN . Pick Lists skipped per user direction because picking uses the existing QR scanner app. Verified MR totals, WT issue/receipt movements, intercompany GL, final DN stock deduction, SO references, and delivered quantity. |

## Files changed

- 
- 
- 
- 

## Defects corrected

- Partial WT defaults must use , in stock UOM, rather than requested transaction UOM quantity.
- Fully served, cancelled, closed and stopped Material Requests must not be offered for WT fulfillment.
- WT progress aggregation must be keyed to the exact Material Request Item. Historical references without item IDs are only attributed where the item code identifies one MR row; ambiguous rows are logged and left unassigned.
- Issuance and receipt are separate quantities. MR  and  are recalculated from valid submitted WT details.
- Received quantity is counted only after the WT reaches , so scans entered before destination posting remain in transit; receipt shortages on a completed WT do not remain incorrectly classified as in transit.
- WT rows must reference an MR item belonging to the referenced MR with matching item code and warehouse route. Aggregate current document quantities and lock MR rows for over-service validation.
- Native ERPNext SO mapping already retains SO/SO Item references and computes unrequested quantities, but does not expose the provincial inventory/request quantity choice. The new action covers that branch need.

## Acceptance record

**Development site:**  via browser origin  (Bench Frappe 16.17.5, ERPNext 16.17.0, qcmc_logic 0.0.1). Connectivity was verified with  and by loading Desk in Playwright.

**Executed checks:**

-  — TEST PASSED, 12/12, including branch warehouse fallback, plant-to-province MR-linked validation, and plant-to-provincial picker route.
-  — TEST PASSED, 9/9.
-  — TEST PASSED, 43/43.
- Initial  discovery failed because stale tests imported  and removed SO-type APIs with no production callers. Replaced those obsolete tests with coverage for the current provincial SO supply selector; the corrected module passes 2/2 (see rerun below).
-  — BUILD PASSED.
-  — COMPLETED.
- Final regression/build pass after the PWT changes:  — 9/9 passed;  — 43/43 passed;  and  completed.
- Scoped regression rerun on 2026-12-18:  — 15/15;  — 9/9;  — 9/9;  — 8/8;  — 11/11;  — 43/43. Total: 95 passing tests.
- Added provincial regression coverage for two SO-linked Material Requests with duplicate item codes and exact MR Item references, stock-quantity remaining defaults across multiple MRs, exact-row issuance/receipt progress with ambiguous legacy references excluded, and stock-UOM to SO transaction-UOM conversion.
-  — PASS, 2/2 after replacing stale tests that imported removed, unreferenced Sales Order/work-order selector APIs with regression coverage for the current provincial SO supply selector. The selector correctly excludes delivered and already-requested stock quantity and enforces branch transaction access.
- Combined total across the six other scoped suites and the corrected SO module: 97 passing tests.
- Python compilation, JavaScript syntax check, and scoped whitespace check — PASSED.

**UI/transaction acceptance (2026-12-17; development site via Playwright):** Created Sales Order  for customer , item , quantity 1,000 PC, branch warehouse , PO , delivery date 2026-12-24. The SO was submitted in  and is now fully delivered with . Created submitted Material Request  for 1,000 PC, source , target , with native references to SO  and SO Item ; MR Item .

Item classification is , with active mapping  from  to . Created and completed two partial Warehouse Transfers from the MR's native Create action:  for 600 PC and  for 400 PC. Both retain MR and MR Item references, and both are received at . Read-only checks verified MR ordered and received totals of 1,000; per-WT issued/received quantities are 600 and 400. Stock Ledger Entries show matching source deductions and destination receipts. Intercompany GL entries were created for each WT: PHP 132 for the 600-unit leg and PHP 88 for the 400-unit leg, with source-company transfer receivable/sales/COGS/inventory entries and target-company inventory/advances-to-affiliates entries.

Per explicit user direction, Pick Lists were not created; picking is handled by the existing QR scanner app, outside this run's implementation. Delivery Note  was created from the SO's native Create action as a 1,000-PC draft at ; its item row references SO  and SO Item . Playwright attempted submission using the actual delivery posting confirmation. The first submit attempt returned HTTP 417 because the company Item Default was not configured. After the development configuration was populated with expense account , retried the actual Playwright delivery posting confirmation; DN  reached workflow state  and docstatus 1 (ERPNext status ). Desk confirmed “Sales Order 26-00056 is fully delivered.” Read-only verification confirms the DN item remains linked to SO  / SO Item , qty 1,000, with warehouse  and that expense account. The SO Item has qty 1,000 and delivered_qty 1,000. The DN generated a Stock Ledger Entry for  in  of -1,000 PC under . PWT-05 end-to-end acceptance passed; no DN GL posting was in scope because no Sales Invoice was created.

## Outstanding

- No known PWT implementation or acceptance blockers remain. Pick Lists are intentionally skipped per user direction because picking is handled by the existing QR scanner app.

## Additional implementation defects found during PWT-05

- Sales Order dialogs for branch Material Request creation and quantity selection had a close/resolve race:  could resolve  before the primary action returned values. The dialogs now settle exactly once.
- The WT picker context guard incorrectly required a shared Location whenever either warehouse was provincial. Plant-to-provincial flow now requires shared Location only when both endpoints are provincial. Added regression test .

## Provincial LOCAL extension through billing — 2026-12-18

This section supersedes the earlier scope ending at Delivery Note for the two subsequent development acceptance runs. The original intercompany partial-WT test remains accepted through DN only.

Approved operational sequence:
1. Sales Coordinator creates SO for the provincial customer, LOCAL type, provincial FG warehouse, header delivery date; submit for approval and approve.
2. Branch requests selected outstanding supply quantity via SO-linked Material Request (Material Transfer), with plant source and provincial target. Preserve exact SO Item references.
3. Plant creates custom Warehouse Transfer from MR, issues quantity; branch receives actual quantity and completes receipt. Issuance and receipt may occur on different dates. Preserve exact MR Item references and stock UOM. No native Stock Entry substitution.
4. Branch prepares customer delivery using existing QR picking process; no Pick List in these acceptance runs. Create DN from original SO, enter DR number, retain SO Item and branch warehouse. Submit for Delivery, then Tag To Active with actual posting date/time confirmation. DN must be submitted before SI submission; draft DN to draft SI is permitted.
5. Create SI from DN, retain DN/SO item links, enter business invoice number (custom_invoice_number), verify company item defaults, VAT/CWT template, submit. Invoice-stage CWT reduces receivable; do not duplicate it at collection.
6. Create Collection Receipt against submitted invoice; native generated Payment Entries handle accounting. See COLLECTION_RECEIPT_DEVELOPMENT.md for detailed acceptance.

### Actual development fixtures

| Stage | LOCAL run 1 | LOCAL run 2 |
|---|---|---|
| Company/customer | Multiplast / 197 BIGROCK HOUSEWARE | Same |
| Item / qty | VFA.5 / 1000 PC | VFA.5 / 25641 PC |
| SO | 26-00057 | 26-00058 |
| MR | WRF-2612-00002 | WRF-2612-00003 |
| WT | MC-MC1-FGWT26-00003 | MC-MC1-FGWT26-00004 |
| Source / destination | FG - MC1 / FG - Laguna - MC | Same |
| DR | UAT-LAG-001 | UAT-LAG-002 |
| DN | MAT-DN-2026-00296 | MAT-DN-2026-00297 |
| SI | ACC-SINV-2026-00071 | ACC-SINV-2026-00072 |
| Collection Receipt | CR-2026-20682 | CR-2026-20687 |
| Generated PE | ACC-REC-2026-00042 | ACC-REC-2026-00043 |
| Rounded SI receivable | 387 | 9911 |
| Settlement | 387 cash; paid | 9000 cash + 500 discount; 411 residual classified |

Both runs completed through submitted DN and SI. User manually confirmed actual delivery posting. Run 1 DN SLE -1000 PC, GL COGS debit 90 / temporary inventory credit 90; SI AR debit 387, CWT debit 3.48, VAT credit 41.79, sales credit 348.21, rounding credit 0.48. PE cash debit / AR credit 387, active PLE -387, invoice outstanding zero. Run 2 invoice gross 9999.99, VAT 1071.43, CWT -89.29, rounded receivable 9911; PE GL cash 9000 + discount 500 / AR 9500, PLE -9500, invoice outstanding 411. Run 2 DN SLE and invoice GL not independently re-queried. Run 1 transfer date was later than receipt date in test fixture; run 2 both dates 2026-12-18.

### Provincial LOCAL delivery release correction
The HO delivery-schedule release gate originally rejected provincial LOCAL DN. Added scoped eligibility in qcmc_logic/api/delivery_printing_service.py and caller qcmc_logic/api/delivery_schedule_service.py: exact submitted LOCAL SO and item links, matching company/customer/item/warehouse, active provincial warehouse and eligible SO status. Eligible provincial LOCAL route requires DR number and warehouse transaction access; other routes retain HO V2 release gate. No workflow or permission changes. Runtime release verified in the two LOCAL runs. Item VFA.5 MC defaults were populated manually by user; QC defaults preserved.

### Connections and outstanding
MR to WT dashboard connection verified in Playwright (WRF-2612-00002 to MC-MC1-FGWT26-00003). Reverse WT dashboard runtime check pending; SI to Collection Receipt dashboard source added, runtime count/click pending. No new schema or production/EDI activation. Fixtures retained. The two LOCAL backend transaction runs are accepted; final Collection Receipt frontend and rounded CWT scenario remain tracked separately. Do not claim full frontend acceptance or expand scope without approval.
