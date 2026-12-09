# Master checklist — stable IDs
Historical 17/40 complete (42.5%); retained for comparison, not the active EDI transfer progress denominator.

2026-12-09 scope clarification: EDI_TRANSFER_EXECUTION_CHECKLIST.md is the active ordered execution backlog (T01–T10). Native trigger effects N01–N07 are legacy-owned, not open EDI development work. Rollout gates R01–R03 are separate. Implement source-based owned INSERT/UPDATE/status cancellation with correct native field initialization/order, stable mappings, snapshots and duplicate prevention. Do not expand manual trigger replicas or investigate unrelated native edge cases. Retain native verification as a representative integration readiness check, not a parallel implementation. Preserve historical checklist IDs and prior evidence; 17/40 is archival and 10/13 is staging coverage only. No live activation without approval.
| ID | Task | Status |
|---|---|---|
| A01 | Verify Bridge and database connectivity | Done |
| A02 | Inspect all nine legacy tables ARIS | Done |
| A03 | Inspect all nine legacy tables ARISMC | Done |
| A04 | Verify primary keys and schema differences | Done |
| A05 | Profile legacy statuses and document types | Done |
| A06 | Inspect ERPNext source metadata | Done |
| A07 | Inspect sample Payment Entry and Credit Note records | Done |
| A08 | Identify active legacy triggers | Done |
| A09 | Review existing EDI infrastructure | Done |
| A10 | Establish preliminary EDI MVP architecture | Done |
| B01 | Analyze complete OR trigger definitions | Partial |
| B02 | Determine C/B/D/G payment classification | Done |
| B03 | Verify gross, net, CWT and FOB formulas | Partial |
| B04 | Investigate custom underpayment breakdown | Done |
| B05 | Inspect DMCM application and subsidiary logic | Partial |
| B06 | Investigate legacy intercompany collections | Deferred/partial |
| B07 | Inspect Sales Return inventory and subsidiary logic | Partial |
| B08 | Verify Credit Note and Return DN linkage | Partial |
| B09 | Study Payment Ledger Entry reconciliation behavior | Partial |
| B10 | Confirm ARISMC DN/SI EDI dependencies | Done |
| B11 | Finalize legacy numbering and status mapping | Partial |
| B12 | Inspect existing SQL Server Agent jobs for PDC maturity | Done |
| B13 | Verify default values for unused return location and lot fields | Done |
| C01 | Create staging tables for all nine legacy tables | Done |
| C02 | Implement payment mode and GL account mappings | Partial |
| C03 | Implement Official Receipt extraction and posting | Partial |
| C04 | Implement Debit/Credit Memo transformation | Partial — CM01 passed both; Debit Note journal candidate installed, positive source blocked; applied credits/cancellation pending |
| C05 | Implement Sales Return transformation | Partial — QC Hold and MC1 linked physical returns passed INSERT/SKIP; production grade source/other modes and native acceptance pending |
| C06 | Implement document application synchronization | Partial — CM/SR active PLE previews verified both; applied-credit evidence and writer pending |
| C07 | Implement cancellation and reversal | Partial — QC/MC full cash and MC combined subsequent CWT/discount cancellation passed; native trigger-backed writer/readiness pending; no further manual trigger replication |
| C08 | Integrate snapshot-based change detection | Partial |
| C09 | Implement collision-safe legacy number conversion | Partial |
| D01 | Execute QC acceptance tests | Partial — OR01–04 passed staging |
| D02 | Execute MC acceptance tests | Partial — OR05 PDC, OR06/OR07 cash and OR09 full cash cancellation passed staging; broader coverage pending |
| D03 | Test duplicate prevention and atomic rollback | Partial — OR04 exact replay and QC/MC number rollback passed |
| D04 | Build receivable reconciliation report | Partial — QC cash pilot report and two-company invoice subsidiary reconciliation verified |
| D05 | Verify accounting and inventory parity | Partial — existing balances MATCH; QC/MC fresh cash insertion and full cash reversal passed; MC PDC subsidiary MATCH; broader reversals pending |
| D06 | Integrate SQL Server Agent scheduling | Partial — production queue preview passed both; dispatch and job activation pending |
| D07 | Configure and verify non-exempt EDI job execution identity | Pending readiness gate — existing QC staging job disabled, exempt owner; separate approved identity required |
| D08 | Create end-to-end ERPNext test transactions | Done |
