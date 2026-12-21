ALTER PROCEDURE dbo.sp_EDI_EG_LiveQueueIntake
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @FromModified datetime,@ToModified datetime,@MaxPerType int=200,@Persist bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF @Persist IS NULL OR @@TRANCOUNT<>0 OR DATEPART(ms,@FromModified)<>0 OR DATEPART(ms,@ToModified)<>0 BEGIN RAISERROR('Queue requires whole-second scan boundaries and no ambient transaction.',16,1); RETURN; END;
IF @Persist=1 AND (NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName='LiveBatch_QC_LIVE' AND Enabled=1 AND PilotOrder IS NULL) OR @ToModified>DATEADD(minute,-5,GETDATE())) BEGIN RAISERROR('Queue persistence disabled or scan cutoff too recent.',16,1); RETURN; END;
IF DB_NAME()<>'ARIS' OR @FromModified IS NULL OR @ToModified IS NULL OR @FromModified>=@ToModified OR DATEDIFF(day,@FromModified,@ToModified)>7 OR @MaxPerType IS NULL OR @MaxPerType NOT BETWEEN 1 AND 1000 BEGIN RAISERROR('Specify a bounded modified-time window of at most seven days and limit 1 to 1000.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@f varchar(19),@t varchar(19),@lim varchar(12),@filter nvarchar(500),@orFilter nvarchar(1000),@pleModified nvarchar(1000),@creditModified nvarchar(1200),@creditFilter nvarchar(1800);
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
SET @f=CONVERT(varchar(19),@FromModified,120); SET @t=CONVERT(varchar(19),@ToModified,120); SET @lim=CONVERT(varchar(12),@MaxPerType+1);
SET @filter=N' AND s.company=''QC Styropackaging Corporation'' AND s.modified>='''+@f+''' AND s.modified<'''+@t+''' ORDER BY s.modified,s.name LIMIT '+@lim;
SET @pleModified=N'(SELECT MAX(l.modified) FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' l WHERE l.voucher_type=''Payment Entry'' AND l.voucher_no=s.name)';
SET @orFilter=N' AND s.company=''QC Styropackaging Corporation'' AND (s.modified>='''+@f+''' AND s.modified<'''+@t+''' OR EXISTS (SELECT 1 FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' l WHERE l.voucher_type=''Payment Entry'' AND l.voucher_no=s.name AND l.modified>='''+@f+''' AND l.modified<'''+@t+''')) ORDER BY GREATEST(s.modified,IFNULL('+@pleModified+',s.modified)),s.name LIMIT '+@lim;
SET @creditModified=N'(SELECT MAX(l.modified) FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' l WHERE (l.voucher_type=''Sales Invoice'' AND l.voucher_no=s.name) OR (l.against_voucher_type=''Sales Invoice'' AND l.against_voucher_no=s.name))';
SET @creditFilter=N' AND s.company=''QC Styropackaging Corporation'' AND (s.modified>='''+@f+''' AND s.modified<'''+@t+''' OR (s.is_return=1 AND EXISTS (SELECT 1 FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' l WHERE ((l.voucher_type=''Sales Invoice'' AND l.voucher_no=s.name) OR (l.against_voucher_type=''Sales Invoice'' AND l.against_voucher_no=s.name)) AND l.modified>='''+@f+''' AND l.modified<'''+@t+'''))) ORDER BY IF(s.is_return=1,GREATEST(s.modified,IFNULL('+@creditModified+',s.modified)),s.modified),s.name LIMIT '+@lim;
CREATE TABLE #q(SourceType varchar(20),DocumentNo varchar(140),SourceStatus int,Modified datetime,Warehouse varchar(140),LegacyNo varchar(140),SourceRef varchar(140),LegacyRef varchar(140),Mode varchar(140),ReferenceCount int);
SET @r=N'SELECT ''SO'',s.name,s.docstatus,s.modified,s.set_warehouse,s.name,NULL,NULL,s.status,0 FROM '+@db+N'tabSales Order'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.is_return=1,''RETURN_DN'',''DR''),s.name,s.docstatus,s.modified,s.set_warehouse,s.custom_dr_number,IF(s.is_return=1,s.return_against,(SELECT MIN(i.against_sales_order) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name)),NULL,NULL,(SELECT COUNT(DISTINCT NULLIF(i.against_sales_order,'''')) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabDelivery Note'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT CASE WHEN s.is_return=0 THEN ''SI'' WHEN s.update_stock=1 OR EXISTS(SELECT 1 FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i JOIN '+@db+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent=s.name AND d.is_return=1) THEN ''SR'' ELSE ''CM'' END,s.name,s.docstatus,IF(s.is_return=1,GREATEST(s.modified,IFNULL('+@creditModified+N',s.modified)),s.modified),IF(s.is_return=1,COALESCE(o.set_warehouse,s.set_warehouse),s.set_warehouse),s.custom_invoice_number,s.return_against,s.custom_delivery_number,NULL,0 FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against WHERE 1=1'+@creditFilter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT ''OR'',s.name,s.docstatus,GREATEST(s.modified,IFNULL('+@pleModified+N',s.modified)),(SELECT MIN(i.set_warehouse) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),NULL,(SELECT MIN(r.reference_name) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name),(SELECT MIN(i.custom_invoice_number) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),s.mode_of_payment,(SELECT COUNT(*) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name) FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' s WHERE s.payment_type=''Receive'''+@orFilter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.voucher_type=''Debit Note'',''DM'',''JE_CREDIT''),s.name,s.docstatus,s.modified,NULL,NULL,NULL,NULL,s.voucher_type,0 FROM '+@db+N'tabJournal Entry'+NCHAR(96)+N' s WHERE s.voucher_type IN (''Debit Note'',''Credit Note'')'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;

-- A full family window must fit; never discard the extra sentinel row or advance a checkpoint on overflow.
IF EXISTS(SELECT 1 FROM #q GROUP BY CASE WHEN SourceType IN ('DR','RETURN_DN') THEN 'DN' WHEN SourceType IN ('SI','CM','SR') THEN 'SI' WHEN SourceType IN ('DM','JE_CREDIT') THEN 'JE' ELSE SourceType END HAVING COUNT(*)>@MaxPerType)
BEGIN SELECT 'WINDOW_OVERFLOW' EDIAction,@FromModified FromModified,@ToModified ToModified,@MaxPerType MaxPerType; RETURN; END;
SELECT q.*,CASE SourceType WHEN 'SO' THEN 'SalesOrder_QC_LIVE' WHEN 'DR' THEN 'DeliveryNote_QC_LIVE' WHEN 'SI' THEN 'SalesInvoice_QC_LIVE' WHEN 'CM' THEN 'CreditMemo_QC_LIVE' WHEN 'SR' THEN 'SalesReturn_QC_LIVE' WHEN 'OR' THEN CASE Mode WHEN 'Cash' THEN 'PaymentEntry_QC_LIVE' WHEN 'Cheque' THEN 'PaymentEntryCheque_QC_LIVE' END WHEN 'DM' THEN 'DebitMemo_QC_LIVE' END IntegrationName,
CASE WHEN SourceType IN ('SO','DR','SI') THEN LegacyNo WHEN SourceType IN ('OR','CM','SR','DM') THEN (SELECT MAX(m.LegacyDocumentNo) FROM dbo.tEDIReceivableDocumentMap m WHERE m.SourceCompany=N'QC Styropackaging Corporation' AND m.SourceDocType=CASE q.SourceType WHEN 'OR' THEN 'LIVE:Payment Entry' WHEN 'DM' THEN 'LIVE:Journal Entry' ELSE 'LIVE:Sales Invoice' END AND m.SourceDocumentNo=q.DocumentNo COLLATE DATABASE_DEFAULT AND m.LegacyDocType=q.SourceType AND (q.SourceType='SR' OR m.SourceDetailKey='')) END MappedNo,
CASE WHEN SourceStatus=2 THEN CASE SourceType WHEN 'OR' THEN 10 WHEN 'CM' THEN 11 WHEN 'DM' THEN 11 WHEN 'SR' THEN 12 WHEN 'SI' THEN 13 WHEN 'DR' THEN 14 WHEN 'SO' THEN 15 ELSE 19 END ELSE CASE SourceType WHEN 'SO' THEN 20 WHEN 'DR' THEN 21 WHEN 'SI' THEN 22 WHEN 'CM' THEN 23 WHEN 'SR' THEN 24 WHEN 'DM' THEN 25 WHEN 'OR' THEN 26 ELSE 29 END END SequenceNo
INTO #work FROM #q q;
SELECT w.*,t.LastAction,t.Status TrackingStatus,t.LastSyncDate,
CASE WHEN w.SourceType IN ('SO','DR','SI','CM','SR','OR','DM') AND w.SourceStatus=2 THEN 'sp_EDI_EG_UpdateCancelledDocument_Live'
 WHEN w.SourceType='SO' THEN 'sp_EDI_EG_SalesOrder_Live' WHEN w.SourceType='DR' THEN 'sp_EDI_EG_DeliveryNote_Live' WHEN w.SourceType='SI' THEN 'sp_EDI_EG_SalesInvoice_Live' WHEN w.SourceType='CM' THEN 'sp_EDI_EG_CreditMemo_Live' WHEN w.SourceType='SR' THEN 'sp_EDI_EG_SalesReturn_Live' WHEN w.SourceType='DM' THEN 'sp_EDI_EG_DebitMemo_Live' WHEN w.SourceType='OR' AND w.Mode IN ('Cash','Cheque') THEN 'sp_EDI_EG_CreateReceipt_Live' END ProcedureName,
CASE WHEN EXISTS(SELECT 1 FROM dbo.tEDISettings s WHERE s.IntegrationName=w.IntegrationName COLLATE DATABASE_DEFAULT AND s.Enabled=1) THEN 1 ELSE 0 END IntegrationEnabled
INTO #plan FROM #work w LEFT JOIN dbo.tEDITransaction t ON t.IntegrationName=w.IntegrationName COLLATE DATABASE_DEFAULT AND t.DocumentNo=w.DocumentNo COLLATE DATABASE_DEFAULT;
SELECT p.*,
CASE
WHEN SourceStatus=0 THEN 'DRAFT'
WHEN SourceType='RETURN_DN' THEN 'LINKED_CREDIT_REQUIRED'
WHEN SourceType='JE_CREDIT' THEN 'MEMO_SOURCE_REVIEW'
WHEN SourceStatus=2 AND TrackingStatus IS NULL THEN 'UNTRACKED_CANCELLED'
WHEN SourceStatus=2 AND LastAction='CANCEL' THEN 'CANCELLATION_REPLAY'
WHEN SourceStatus=2 AND ProcedureName IS NOT NULL THEN 'CANCEL_PREVIEW'
WHEN SourceStatus<>1 THEN 'SOURCE_STATUS_REVIEW'
WHEN SourceType<>'DM' AND NOT(SourceType='OR' AND ISNULL(Warehouse,'')='') AND ISNULL(Warehouse,'') NOT IN ('FG - EDSA','FG - Guyong','FG - Sta Clara','FG - Laguna - QC','FG - La Union - QC','FG - Pampanga - QC','FG - Quezon - QC') THEN 'WAREHOUSE_REVIEW'
WHEN SourceType='SO' AND Warehouse NOT IN ('FG - EDSA','FG - Guyong','FG - Laguna - QC','FG - La Union - QC','FG - Pampanga - QC','FG - Quezon - QC') THEN 'SO_ROUTE_REVIEW'
WHEN SourceType='DR' AND (ReferenceCount<>1 OR ISNULL(LEN(LegacyNo),0) NOT BETWEEN 1 AND 10 OR ISNULL(SourceRef,'')='') THEN 'DR_REFERENCE_REVIEW'
WHEN SourceType='SI' AND (ISNULL(LEN(LegacyNo),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(LegacyRef),0) NOT BETWEEN 1 AND 10) THEN 'SI_REFERENCE_REVIEW'
WHEN ProcedureName IS NULL OR OBJECT_ID('dbo.'+ProcedureName,'P') IS NULL THEN 'WRITER_NOT_INSTALLED'
WHEN SourceType='OR' AND NOT EXISTS(SELECT 1 FROM dbo.tEDIReceivableModeMap m WHERE m.SourceMode=p.Mode COLLATE DATABASE_DEFAULT AND m.Enabled=1) THEN 'PAYMENT_MODE_DISABLED'

WHEN SourceType='DR' AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesOrder_QC_LIVE' AND x.DocumentNo=p.SourceRef COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE')) THEN 'WAIT_SO'
WHEN SourceType='SI' AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='DeliveryNote_QC_LIVE' AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE') AND LEFT(x.SyncedSnapshot,CHARINDEX('|',x.SyncedSnapshot+'|')-1)=p.LegacyRef COLLATE DATABASE_DEFAULT) THEN 'WAIT_DR'
WHEN SourceType IN ('CM','SR') AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesInvoice_QC_LIVE' AND x.DocumentNo=p.SourceRef COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE')) THEN 'WAIT_SI'
WHEN LastAction='CANCEL' THEN 'CANCELLED_SOURCE_REVIEW'
WHEN TrackingStatus='Synced' THEN 'RECHECK_PREVIEW'
ELSE 'INSERT_PREVIEW' END PlanStatus INTO #result FROM #plan p;

-- Document identity is stable by source family, even if a credit is reclassified.
SELECT CASE WHEN SourceType IN ('DR','RETURN_DN') THEN 'DN' WHEN SourceType IN ('SI','CM','SR') THEN 'SI' WHEN SourceType IN ('DM','JE_CREDIT') THEN 'JE' ELSE SourceType END+':'+DocumentNo QueueKey,
 SourceType,DocumentNo,SourceStatus,Modified,Warehouse,Mode,SequenceNo,PlanStatus,
 CONVERT(nvarchar(max),(SELECT p.SourceType typ,p.DocumentNo doc,p.SourceStatus ds,CONVERT(varchar(23),p.Modified,121) modified,p.Warehouse wh,p.Mode mode,p.LegacyNo legacy,p.SourceRef source_ref,p.LegacyRef legacy_ref,p.ReferenceCount refs FOR XML RAW('source'),TYPE)) SourceVersion,
 CASE WHEN SourceStatus=0 THEN 'DRAFT' WHEN PlanStatus IN ('INSERT_PREVIEW','RECHECK_PREVIEW','CANCEL_PREVIEW','CANCELLATION_REPLAY') THEN 'QUEUED' ELSE 'REVIEW' END DesiredStatus
INTO #intake FROM #result p;
IF EXISTS(SELECT 1 FROM #intake WHERE LEN(QueueKey)>140) OR EXISTS(SELECT 1 FROM #intake GROUP BY QueueKey HAVING COUNT(*)<>1) BEGIN RAISERROR('Ambiguous or oversized queue identity.',16,1); RETURN; END;
DECLARE @queue varchar(50),@control varchar(50),@last datetime,@stamp varchar(23),@lock int,@new int,@changed int,@err nvarchar(2048);
SET @queue='LiveQueue_QC_META'; SET @control='LiveQueue_QC_CTL'; SET @stamp=CONVERT(varchar(23),@ToModified,121);
-- Review rows can become eligible after a parent is synchronized, even when the source was not modified again.
CREATE TABLE #wait(QueueKey varchar(140),Reason varchar(40),SourceRef varchar(140),LegacyRef varchar(140));
DECLARE @waitKey varchar(140),@waitReason varchar(40),@waitPayload nvarchar(max),@waitHandle int;
SET @waitHandle=NULL;
DECLARE waitq CURSOR LOCAL FAST_FORWARD FOR SELECT DocumentNo,ErrorMessage,SyncedSnapshot FROM dbo.tEDITransaction WHERE IntegrationName=@queue AND Status='REVIEW' AND ErrorMessage IN ('WAIT_SO','WAIT_DR','WAIT_SI','WAIT_DM');
OPEN waitq; FETCH NEXT FROM waitq INTO @waitKey,@waitReason,@waitPayload;
WHILE @@FETCH_STATUS=0 BEGIN
 EXEC sp_xml_preparedocument @waitHandle OUTPUT,@waitPayload;
 INSERT #wait SELECT @waitKey,@waitReason,source_ref,legacy_ref FROM OPENXML(@waitHandle,'/source',1) WITH(source_ref varchar(140),legacy_ref varchar(140));
 EXEC sp_xml_removedocument @waitHandle; SET @waitHandle=NULL;
 FETCH NEXT FROM waitq INTO @waitKey,@waitReason,@waitPayload;
END; CLOSE waitq; DEALLOCATE waitq;
-- Recheck all current Journal Entry references of durable WAIT_DM receipts.
CREATE TABLE #dmwait(QueueKey varchar(140),SourceDoc varchar(140),MemoDoc varchar(140));
DECLARE @dmKey varchar(140),@dmDoc varchar(140);
DECLARE dmwait CURSOR LOCAL FAST_FORWARD FOR SELECT QueueKey FROM #wait WHERE Reason='WAIT_DM' AND QueueKey LIKE 'OR:ACC-REC-%' AND SUBSTRING(QueueKey,4,140) NOT LIKE '%[^a-zA-Z0-9-]%';
OPEN dmwait; FETCH NEXT FROM dmwait INTO @dmKey;
WHILE @@FETCH_STATUS=0 BEGIN
 SET @dmDoc=SUBSTRING(@dmKey,4,140);
 SET @r=N'SELECT ''OR:'+@dmDoc+''',p.name,r.reference_name FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' p JOIN '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r ON r.parent=p.name WHERE p.name='''+@dmDoc+''' AND p.docstatus=1 AND p.company=''QC Styropackaging Corporation'' AND r.reference_doctype=''Journal Entry''';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #dmwait EXEC sp_executesql @q;
 FETCH NEXT FROM dmwait INTO @dmKey;
END; CLOSE dmwait; DEALLOCATE dmwait;
SELECT DISTINCT d.QueueKey INTO #dmready FROM #dmwait d WHERE NOT EXISTS(SELECT 1 FROM #dmwait a WHERE a.QueueKey=d.QueueKey AND (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap m JOIN dbo.tEDITransaction t ON t.IntegrationName='DebitMemo_QC_LIVE' AND t.DocumentNo=m.SourceDocumentNo AND t.Status='Synced' AND t.LastAction IN ('INSERT','UPDATE','SKIP') AND t.SyncedSnapshot=m.LegacyDocumentNo WHERE m.SourceCompany=N'QC Styropackaging Corporation' AND m.SourceDocType='LIVE:Journal Entry' AND m.SourceDocumentNo=a.MemoDoc COLLATE DATABASE_DEFAULT AND m.SourceDetailKey='' AND m.LegacyDocType='DM')<>1);
SELECT w.QueueKey INTO #reopen FROM #wait w WHERE NOT EXISTS(SELECT 1 FROM #intake i WHERE i.QueueKey=w.QueueKey COLLATE DATABASE_DEFAULT) AND (
 (w.Reason='WAIT_DM' AND EXISTS(SELECT 1 FROM #dmready d WHERE d.QueueKey=w.QueueKey))
 OR (w.Reason='WAIT_SO' AND EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesOrder_QC_LIVE' AND x.DocumentNo=w.SourceRef COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE')))
 OR (w.Reason='WAIT_DR' AND EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='DeliveryNote_QC_LIVE' AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE') AND LEFT(x.SyncedSnapshot,CHARINDEX('|',x.SyncedSnapshot+'|')-1)=w.LegacyRef COLLATE DATABASE_DEFAULT))
 OR (w.Reason='WAIT_SI' AND EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesInvoice_QC_LIVE' AND x.DocumentNo=w.SourceRef COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE'))));
IF @Persist=0 BEGIN
 SELECT i.SourceType,i.DocumentNo,i.QueueKey,i.Modified,i.PlanStatus,i.DesiredStatus,CASE WHEN t.DocumentNo IS NULL THEN 'NEW' WHEN CONVERT(varbinary(max),t.SyncedSnapshot)<>CONVERT(varbinary(max),i.SourceVersion) THEN 'SOURCE_CHANGED' WHEN t.Status='REVIEW' AND i.DesiredStatus='QUEUED' THEN 'REOPEN' ELSE 'UNCHANGED' END IntakeAction FROM #intake i LEFT JOIN dbo.tEDITransaction t ON t.IntegrationName=@queue AND t.DocumentNo=i.QueueKey COLLATE DATABASE_DEFAULT ORDER BY i.SequenceNo,i.Modified,i.DocumentNo;
 SELECT QueueKey,'DEPENDENCY_RESOLVED' IntakeAction FROM #reopen ORDER BY QueueKey;
 SELECT 'INTAKE_PREVIEW' EDIAction,COUNT(*) Documents,0 CheckpointAdvanced FROM #intake; RETURN;
END;
BEGIN TRY
 BEGIN TRANSACTION;
 EXEC @lock=sys.sp_getapplock @Resource='EDI_LIVE_QUEUE_QC',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('Queue intake lock unavailable.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='LiveBatch_QC_LIVE' AND Enabled=1 AND PilotOrder IS NULL) RAISERROR('Queue persistence disabled.',16,1);
 SELECT @last=CONVERT(datetime,SyncedSnapshot,121) FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@control AND DocumentNo='SCAN_CHECKPOINT';
 IF @last IS NOT NULL AND @last<>@FromModified RAISERROR('Start must equal the existing scan checkpoint.',16,1);
 -- No writer snapshots are touched. Pending old documents survive advancement.
 UPDATE t SET SyncedSnapshot=i.SourceVersion,LastAction=i.SourceType,Status=i.DesiredStatus,LastSyncDate=NULL,LastAttemptDate=NULL,RetryCount=0,ErrorMessage=i.PlanStatus
 FROM dbo.tEDITransaction t JOIN #intake i ON t.DocumentNo=i.QueueKey COLLATE DATABASE_DEFAULT
 WHERE t.IntegrationName=@queue AND (CONVERT(varbinary(max),t.SyncedSnapshot)<>CONVERT(varbinary(max),i.SourceVersion) OR t.SyncedSnapshot IS NULL OR (t.Status='REVIEW' AND i.DesiredStatus='QUEUED'));
 SET @changed=@@ROWCOUNT;
 UPDATE t SET Status='QUEUED',LastAttemptDate=NULL,RetryCount=0,ErrorMessage='DEPENDENCY_RESOLVED'
 FROM dbo.tEDITransaction t JOIN #reopen r ON r.QueueKey=t.DocumentNo COLLATE DATABASE_DEFAULT
 WHERE t.IntegrationName=@queue AND t.Status='REVIEW' AND t.ErrorMessage IN ('WAIT_SO','WAIT_DR','WAIT_SI','WAIT_DM');
 SET @changed=@changed+@@ROWCOUNT;
 INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastAttemptDate,RetryCount,ErrorMessage)
 SELECT @queue,i.QueueKey,i.SourceVersion,i.SourceType,i.DesiredStatus,NULL,0,i.PlanStatus FROM #intake i
 WHERE NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction t WITH(UPDLOCK,HOLDLOCK) WHERE t.IntegrationName=@queue AND t.DocumentNo=i.QueueKey COLLATE DATABASE_DEFAULT);
 SET @new=@@ROWCOUNT;
 IF EXISTS(SELECT 1 FROM #intake i WHERE NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction t WHERE t.IntegrationName=@queue AND t.DocumentNo=i.QueueKey COLLATE DATABASE_DEFAULT AND CONVERT(varbinary(max),t.SyncedSnapshot)=CONVERT(varbinary(max),i.SourceVersion))) RAISERROR('Queue retention incomplete; checkpoint not advanced.',16,1);
 IF @last IS NULL INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,RetryCount) VALUES(@control,'SCAN_CHECKPOINT',@stamp,'SCAN','Synced',GETDATE(),0);
 ELSE UPDATE dbo.tEDITransaction SET SyncedSnapshot=@stamp,LastSyncDate=GETDATE() WHERE IntegrationName=@control AND DocumentNo='SCAN_CHECKPOINT';
 COMMIT;
 SELECT 'INTAKE_RETAINED' EDIAction,@new NewRows,@changed ChangedRows,@ToModified ScanCheckpoint,1 CheckpointAdvanced;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END