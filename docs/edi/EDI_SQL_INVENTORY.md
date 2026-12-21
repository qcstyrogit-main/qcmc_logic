# Permanent SQL inventory — 2026-12-14
Instance qcedsa; ARIS QC / ARISMC MC; SQL Server 2008 SP4. Permanent procedures verified installed in both databases after retirement (44 copies):
- dbo.sp_EDI_EG_CreateReceipt_Live
- dbo.sp_EDI_EG_CreditMemo_Live
- dbo.sp_EDI_EG_DebitMemo_Live
- dbo.sp_EDI_EG_DeliveryNote_Live
- dbo.sp_EDI_EG_LiveQueueIntake
- dbo.sp_EDI_EG_LiveRetryReview
- dbo.sp_EDI_EG_PaymentEntryCash_Live
- dbo.sp_EDI_EG_PaymentEntryCheque_Live
- dbo.sp_EDI_EG_PreviewLiveCreditApplication
- dbo.sp_EDI_EG_PreviewLiveQueue
- dbo.sp_EDI_EG_PreviewPaymentReferences
- dbo.sp_EDI_EG_ReconcileLiveDetails
- dbo.sp_EDI_EG_ReconcileLiveWindow
- dbo.sp_EDI_EG_ReserveReceivableNumber
- dbo.sp_EDI_EG_ResolveFGWarehouse
- dbo.sp_EDI_EG_RunLiveQueue
- dbo.sp_EDI_EG_SalesInvoice_Live
- dbo.sp_EDI_EG_SalesOrder_Live
- dbo.sp_EDI_EG_SalesReturn_Live
- dbo.sp_EDI_EG_SyncCreditApplications_Live
- dbo.sp_EDI_EG_SyncORApplications
- dbo.sp_EDI_EG_UpdateCancelledDocument_Live

Canonical EDI_EG_QC/MC SQL files retained, including allocator. Live source QCMC / _8d91d7e272ff3204; development ERYK_WSL / _796697cd743ac4b2. Operational scheduler should use LiveQueueIntake and RunLiveQueue, not old DispatchLiveBatch. Retain tEDISettings, tEDITransaction, tEDITransactionLog, receivable maps, queue/checkpoint and allocator-dependent staging tables; no table cleanup authorized. Native OR/CM/DM/SR and SO/DR/SI triggers unchanged. Old disabled EDI - Sales Order QC Staging job removed; both unrelated WTS jobs remain disabled. Exact retirement list in EDI_SQL_CLEANUP_REGISTER_20261214.md; all 107 candidate copies removed and verified absent. Recovery package /home/qcmc_admin/edi_backups/edi_archive_20261214/installed_recovery_20261214_152605/ retained. R01–R03 deferred. SQL Agent script is disabled preview only, not production activation.