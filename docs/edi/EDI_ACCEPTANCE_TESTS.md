# Current acceptance summary — 2026-12-14
Evidence levels are distinct; historical full logs and harnesses are in /home/qcmc_admin/edi_backups/edi_archive_20261214/ and original-active-docs. No positive native legacy financial posting accepted.

| Area | Verified evidence |
|---|---|
| SO/DR/SI | Both-company installed actual-table writers, positive previews, staged chains; differential detail/ownership guards inspected; native R02 pending |
| Cash/CWT/discount/PDC | Both-company staging and cancellation evidence; MC combined CWT/discount cancellation; single-CWT source preview; multi-CWT isolated 14/14, multi-discount isolated 8/8 |
| CM | 16/16 source lifecycle checks, full/partial/unapply/reallocate/cancel |
| SR | 14/14 application source checks; SLE reversal and decimal correction CN00048/49, DN00293/94; staging INSERT/SKIP |
| DM | Both-company isolated 22/22 allocation/dependency checks; QC/MC standalone source previews; MC actual 4/4 below |
| Warehouse/UOM | All ten provincial mappings; grade/routing isolated 17/17; MC SO26-04833 factor1000 positive preview; representative DN/SI/SR native acceptance deferred |
| Queue | Both-company empty intake/runner previews, installed dispatch/WAIT_DM guards; populated native acceptance R02 |

## Actual MC source acceptance
Development ERYK_WSL / _796697cd743ac4b2; customer AGES, Debit Note ACC-JV-2026-00027 PHP25. Full PE ACC-REC-2026-00019 PHP25, outstanding0, PLE +25/-25, balanced GL; cancellation restored25. Partial PE ACC-REC-2026-00019-1 PHP10, outstanding15, PLE -10, cancellation restored25. New SI ACC-SINV-2026-00050 PHP31; mixed PE ACC-REC-2026-00019-2 PHP56, JE25/SI31 typed references, PLE -25/-31, cash debit56 and AR credit56; both balances0. Mixed cancellation restored25/31. All three PE then SI and JE cancelled, independently verified docstatus2; active PLE zero. Existing SI ACC-SINV-2026-00036 remains submitted/outstanding530. Mixed inherited partial descriptive Ref Doc label; actual references correct. Cancelled SI header retains31 but active PLE zero. No restricted PE API used; actual Playwright workflow.

## Release acceptance still required
R01 identity; R02 controlled native DML, populated queue, idempotent replay, supported detail amendments/cancellations and native balance reconciliation; R03 checkpoint and scheduling. Preserve all historical test evidence; do not repeat solely to update status.