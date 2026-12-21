# Installed EDI procedure cleanup register — 2026-12-14

COMPLETED 2026-12-14. Historical retirement allowlist below: all 107 candidate copies removed and independently verified absent; all 44 retained copies present. Old disabled QC staging Agent job removed. Recovery definitions, permissions and job metadata saved in /home/qcmc_admin/edi_backups/edi_archive_20261214/installed_recovery_20261214_152605/. Static and textual reference checks passed; dynamic SQL/external clients cannot be completely ruled out. Other developers excluded. Preserve allocator-dependent staging tables and native tables/triggers/maps.

## Staging/pilot — conditional

| Procedure | Databases |
|---|---|
| sp_EDI_ApplyCashInvoiceSubsidiary | ARIS, ARISMC |
| sp_EDI_CancelCashReceiptStaging | ARIS, ARISMC |
| sp_EDI_CancelDeliveryNoteStaging | ARIS, ARISMC |
| sp_EDI_CancelPaymentEntryStaging | ARIS, ARISMC |
| sp_EDI_ChequeBouncePilot | ARIS, ARISMC |
| sp_EDI_ChequeMaturityPilot | ARIS, ARISMC |
| sp_EDI_ChequeStagePilot | ARIS, ARISMC |
| sp_EDI_CreditMemoPilot | ARIS, ARISMC |
| sp_EDI_DebitMemoPilot | ARIS, ARISMC |
| sp_EDI_DeliveryInvoice_Batch | ARIS |
| sp_EDI_DeliveryNote | ARIS, ARISMC |
| sp_EDI_PaymentEntryCashPilot | ARIS, ARISMC |
| sp_EDI_ReconcileSODelivery | ARIS, ARISMC |
| sp_EDI_SalesInvoice | ARIS, ARISMC |
| sp_EDI_SalesOrder | ARIS, ARISMC |
| sp_EDI_SalesOrder_Batch | ARIS, ARISMC |
| sp_EDI_SalesReturnPilot | ARIS, ARISMC |

## Setup/migration candidate

| Procedure | Databases |
|---|---|
| sp_EDI_ConvertProceduresToWSL_20261127 | ARIS |
| sp_EDI_CorrectInvoicePilotType | ARIS |
| sp_EDI_EnableWSL_20261127 | ARIS |
| sp_EDI_InitializeChequeBankMap | ARIS, ARISMC |
| sp_EDI_InitializeDeliveryInvoiceBatch | ARIS |
| sp_EDI_InitializeDeliveryInvoiceStaging | ARIS, ARISMC |
| sp_EDI_InitializeReceivableAccountMappings | ARIS, ARISMC |
| sp_EDI_InitializeReceivableKeys | ARIS, ARISMC |
| sp_EDI_InitializeReceivableStaging | ARIS, ARISMC |
| sp_EDI_InitializeSalesOrderBatch | ARIS, ARISMC |
| sp_EDI_InitializeSalesOrderOtherInstructionStaging | ARIS |
| sp_EDI_InitializeSalesOrderStaging | ARIS, ARISMC |
| sp_EDI_InstallSalesOrderAgentJob | ARIS |
| sp_EDI_PatchOtherInstruction_20261127 | ARIS |
| sp_EDI_SwitchToWSL_20261127 | ARIS |

## Retain

| Procedure | Databases |
|---|---|
| sp_EDI_EG_CreateReceipt_Live | ARIS, ARISMC |
| sp_EDI_EG_CreditMemo_Live | ARIS, ARISMC |
| sp_EDI_EG_DebitMemo_Live | ARIS, ARISMC |
| sp_EDI_EG_DeliveryNote_Live | ARIS, ARISMC |
| sp_EDI_EG_LiveQueueIntake | ARIS, ARISMC |
| sp_EDI_EG_LiveRetryReview | ARIS, ARISMC |
| sp_EDI_EG_PaymentEntryCash_Live | ARIS, ARISMC |
| sp_EDI_EG_PaymentEntryCheque_Live | ARIS, ARISMC |
| sp_EDI_EG_PreviewLiveCreditApplication | ARIS, ARISMC |
| sp_EDI_EG_PreviewLiveQueue | ARIS, ARISMC |
| sp_EDI_EG_PreviewPaymentReferences | ARIS, ARISMC |
| sp_EDI_EG_ReconcileLiveDetails | ARIS, ARISMC |
| sp_EDI_EG_ReconcileLiveWindow | ARIS, ARISMC |
| sp_EDI_EG_ReserveReceivableNumber | ARIS, ARISMC |
| sp_EDI_EG_ResolveFGWarehouse | ARIS, ARISMC |
| sp_EDI_EG_RunLiveQueue | ARIS, ARISMC |
| sp_EDI_EG_SalesInvoice_Live | ARIS, ARISMC |
| sp_EDI_EG_SalesOrder_Live | ARIS, ARISMC |
| sp_EDI_EG_SalesReturn_Live | ARIS, ARISMC |
| sp_EDI_EG_SyncCreditApplications_Live | ARIS, ARISMC |
| sp_EDI_EG_SyncORApplications | ARIS, ARISMC |
| sp_EDI_EG_UpdateCancelledDocument_Live | ARIS, ARISMC |

## Superseded live batch — conditional

| Procedure | Databases |
|---|---|
| sp_EDI_DispatchLiveBatch | ARIS, ARISMC |
| sp_EDI_LiveBatchPlan | ARIS, ARISMC |

## Investigation candidate

| Procedure | Databases |
|---|---|
| sp_EDI_DR_Sample | ARIS, ARISMC |
| sp_EDI_PreviewChequeInstrument | ARIS, ARISMC |
| sp_EDI_PreviewCreditApplication | ARIS, ARISMC |
| sp_EDI_PreviewDevCreditApplications | ARIS, ARISMC |
| sp_EDI_PreviewDevCreditMemo | ARIS, ARISMC |
| sp_EDI_PreviewDevDebitMemo | ARIS, ARISMC |
| sp_EDI_PreviewDevSalesReturn | ARIS, ARISMC |
| sp_EDI_PreviewORApplicationDelta | ARIS, ARISMC |
| sp_EDI_PreviewPaymentAllocationShape | ARIS, ARISMC |
| sp_EDI_PreviewReceivableDeductions | ARIS, ARISMC |
| sp_EDI_PreviewWarehouseRouteEvidence | ARIS, ARISMC |
| sp_EDI_ReceivablePaymentPreview | ARIS, ARISMC |
| sp_EDI_ReconcileInvoiceCollections | ARIS, ARISMC |
| sp_EDI_SalesOrder_Sample | ARIS, ARISMC |

## Outside scope

| Procedure | Databases |
|---|---|
| sp_EDI_FGIssuanceToProduction | ARIS |
| sp_EDI_FGIssuanceToProduction_Worker | ARIS |
| sp_EDI_FGPhysicalCountReviewV3 | ARIS |
| sp_EDI_FGProductionOutputReview | ARIS |
| sp_EDI_FGProductionReturnReview | ARIS |
| sp_EDI_FGWTS_RunScheduledBatch | ARIS |
| sp_EDI_FGWarehouseTransfer | ARIS |
| sp_EDI_InventoryReview | ARIS |
| sp_EDI_IssuanceToProductionReview | ARIS |
| sp_EDI_ProductionOutputReview | ARIS |
| sp_EDI_ProductionReturnReview | ARIS |
| sp_EDI_RMPhysicalCountReview | ARIS |

## Test/diagnostic candidate

| Procedure | Databases |
|---|---|
| sp_EDI_BridgeDeploymentProbe | ARISMC |
| sp_EDI_TestBatchRetry | ARISMC |
| sp_EDI_TestChequeLifecycleRollback | ARIS, ARISMC |
| sp_EDI_TestDMApplicationFixture | ARIS, ARISMC |
| sp_EDI_TestDNCancellationRollback | ARIS |
| sp_EDI_TestDRReplacementReplay | ARIS |
| sp_EDI_TestDebitMemo_DevPreview | ARISMC |
| sp_EDI_TestFinalRegression | ARISMC |
| sp_EDI_TestInstructionRollback | ARISMC |
| sp_EDI_TestMultiInvoiceCWT | ARIS, ARISMC |
| sp_EDI_TestMultiInvoiceDiscount | ARIS, ARISMC |
| sp_EDI_TestORApplicationDelta | ARIS, ARISMC |
| sp_EDI_TestReceivableNumberRollback | ARIS |
| sp_EDI_TestReturnWarehouseGrade | ARIS, ARISMC |