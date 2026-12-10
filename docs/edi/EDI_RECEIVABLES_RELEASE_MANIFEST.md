# Receivables release manifest — 2026-12-10
Turnover target 2026-12-11. Mapping-first: correct source/target identities and fields, representative staging transfer, differential detail INSERT/UPDATE/DELETE/SKIP, source cancellation, then native acceptance. Native legacy triggers own all derived paid/PDC/CWT/inventory balances. No manual subsidiary engine in live paths.
## Canonical procedures
| Transaction | ARIS | ARISMC | Source file |
|---|---|---|---|
| Cash OR | Installed | Installed | EDI_{QC,MC}_PAYMENT_CASH_LIVE.sql |
| Cheque OR | Installed | Installed | EDI_{QC,MC}_PAYMENT_CHEQUE_LIVE.sql |
| OR application delta | Installed | Installed | EDI_{QC,MC}_OR_APPLICATION_SYNC.sql |
| Physical SR | Installed | Installed | EDI_{QC,MC}_SALES_RETURN_LIVE.sql |
| Amount-only CM | Installed | Installed | EDI_{QC,MC}_CREDIT_MEMO_LIVE.sql |
| DM | Installed | Installed | EDI_{QC,MC}_DEBIT_MEMO_LIVE.sql |
| Credit applications | Preview only | Preview only | EDI_{QC,MC}_LIVE_CREDIT_APPLICATION_PREVIEW.sql |
| Cancellation | Installed | Installed | EDI_{QC,MC}_CANCEL_DOCUMENT_LIVE.sql |
All installed transaction writers above use QCMC and actual tables, default preview. Application snapshot integrated into QC/MC cash (no CWT/discount) and QC cheque creation, compiled not posting accepted. OR delta only ordinary SI references, one instrument, prior snapshot. Existing cash/cheque creation still single-invoice restricted. No native posting accepted.
## Destination mapping and evidence
OR: tORHed, tORDet, tORDet2; stable OR/instrument/doc type/doc number keys. QC/MC cash, CWT and cheque staging positive; QC collection discount positive; full cash cancellation both staging positive; temp-table application delta test passed both; actual apply/unapply not executed. Need generalized creation, zero/multiple references, approved routing, MC cheque, CWT/discount/reference mapping, dispatcher.
SR: tSaleRetHed, tSaleRetDet, tSaleRetDet2. QC Hold staging positive. MC candidate source saved, not deployed. Grade/warehouse source mapping and differential changes/application records needed. No duplicate physical and financial return.
CM/DM: tDMCMHed, tDMCMDet, tDMCMDet2. Amount-only CM QC QCM0000002 150 and MC MCM0000002 31 staging INSERT/SKIP positive. DM staging pilot both, positive source acceptance not confirmed in current review. Actual-table DM writer absent. CM detail changes and applications/unapplications pending.
Shared cancellation: installed both, owned status update; native acceptance pending. Never delete whole document to simulate cancellation.
## SQL Agent
Existing EDI - Sales Order QC Staging disabled, owner QCEDSA0/eryk (trigger-exempt). New job QCMC_EDI_TRANSACTION_SYNC requested disabled, direct msdb sp_add_job rejected EDI development SQL source scope denied. EDI_SQL_AGENT_DISABLED_JOB.sql prepared for authorized SSMS execution; job and schedule disabled, preview-only steps. Five-minute proposed schedule, five-minute scan lag. No job created by this session. Future production queue must process reverse-dependency cancellations then SO, DR, SI, CM/SR/DM then OR and application deltas; process item INSERT/UPDATE/DELETE atomically per document. Current runner excludes SR/DM and MC OR, QC OR uses old pilot routes, no OR application dispatch. Persistent queue acceptance, checkpoint, approved non-exempt execution identity and go-live authorization remain gates. Do not enable.
## Priority for turnover
1. Freeze SO/DR/SI manifest; preserve existing staging evidence.
2. Complete missing MC cheque/SR and actual DM writer, generalized OR mapping, CM/SR/DM detail changes and application synchronization.
3. Representative staging/isolated native transfer/update/delete/replay/cancel tests, no repeat trigger replicas.
4. Integrate queue routes; keep all jobs disabled. Report missing/untested scope transparently.
No live financial DML or trigger changes during manifest/job-script preparation.

## 2026-12-10 16:10 deployment update (supersedes missing-writer statements above)
All eight primary procedure types installed in both databases (16/16), plus shared cancellation and OR application writer. MC cheque source preview ACC-REC-2026-01755, SI 798888, 14118, C, account approval pending. MC SR and QC/MC DM installed, positive source/transfer tests pending. QC/MC CM and DM differential account detail operations deployed with MemoDetails snapshots; QC/MC SR differential item operations deployed with ReturnDetails snapshots, unchanged grade/location/lot and no applications, cumulative return excludes current SR. Six altered procedures compiled, not native DML accepted. Preserve native triggers. Remaining: generalized OR creation, special application mapping, credit application writers, cancellation trace UPDATE compatibility and DM cancellation, dispatcher, mapping and representative isolated transfer/update/delete acceptance, non-exempt identity, disabled Agent setup. No live posting authorized. SO/DR/SI release manifest preserved.
## 2026-12-10 queue and application update
Generalized ordinary receipt creation sp_EDI_CreateReceipt_Live and direct CM/SR application synchronization sp_EDI_SyncCreditApplications_Live installed both companies. Shared cancellation extended to DM and ordinary zero/multiple-SI OR; compiled only. Explicit successful return code 10 installed in 19/20 writer modules; MC DM alteration blocked, existing writer retained and excluded from unattended transfer. Both queue runners now require current return 10 plus matching successful trace. Both queue intakes updated to include DM/SR and generalized OR, reverse cancellation and forward dependency order. MC SR grade and MC DM result remain review. Intake preview Dec 9 inclusive to Dec 11 exclusive: QC 44 documents (25 draft, 18 review, 1 queued); MC 38 (29 draft, 5 review, 4 queued). No persistence or checkpoint advance. Queue runner empty previews passed both. This scan does not test native posting or nonempty dispatch. Remaining: special deductions and DM applications, credit application dispatch and PLE-only change capture, provincial routing, MC grade, MC DM return code, representative isolated acceptance, job administration and non-exempt execution identity. Production posting and schedule remain disabled. No live financial data or triggers changed.
