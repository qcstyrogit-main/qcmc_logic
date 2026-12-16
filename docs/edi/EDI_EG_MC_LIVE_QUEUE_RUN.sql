ALTER PROCEDURE dbo.sp_EDI_EG_RunLiveQueue
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @MaxDispatch int=20,@Post bit=0 AS
BEGIN
SET NOCOUNT ON;
IF DB_NAME()<>'ARISMC' OR @Post IS NULL OR @MaxDispatch IS NULL OR @MaxDispatch NOT BETWEEN 1 AND 100 OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid queue runner arguments.',16,1); RETURN; END;
DECLARE @queue varchar(50),@control varchar(50),@batch varchar(50),@lock int,@now datetime,@err nvarchar(2048);
SET @queue='LiveQueue_MC_META'; SET @control='LiveQueue_MC_CTL'; SET @batch='LiveBatch_MC_LIVE'; SET @now=GETDATE();
IF @Post=1 AND (NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName=@batch AND Enabled=1 AND PilotOrder IS NULL) OR LOWER(SYSTEM_USER) IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs')) BEGIN RAISERROR('Queue posting disabled or execution identity exempt.',16,1); RETURN; END;
EXEC @lock=sys.sp_getapplock @Resource='EDI_LIVE_QUEUE_MC',@LockMode='Exclusive',@LockOwner='Session',@LockTimeout=0;
IF @lock<0 BEGIN SELECT 'QUEUE_BUSY' EDIAction; RETURN; END;
BEGIN TRY
-- SQL Server 2008 module settings may have QUOTED_IDENTIFIER OFF. Use OPENXML, not XML methods.
CREATE TABLE #pending(QueueKey varchar(140),QueueStatus varchar(20),RetryCount int,LastAttemptDate datetime,SyncedSnapshot nvarchar(max),SourceType varchar(20),SourceDoc varchar(140),SourceStatus int,SourceModified datetime,Mode varchar(140),Warehouse varchar(140),SourceRef varchar(140),LegacyRef varchar(140),NextAttempt datetime);
DECLARE @pk varchar(140),@qs varchar(20),@rc int,@la datetime,@payload nvarchar(max),@handle int;
SET @handle=NULL;
DECLARE decodeq CURSOR LOCAL FAST_FORWARD FOR SELECT DocumentNo,Status,RetryCount,LastAttemptDate,SyncedSnapshot FROM dbo.tEDITransaction WHERE IntegrationName=@queue AND Status IN ('QUEUED','RETRY');
OPEN decodeq; FETCH NEXT FROM decodeq INTO @pk,@qs,@rc,@la,@payload;
WHILE @@FETCH_STATUS=0 BEGIN
 EXEC sp_xml_preparedocument @handle OUTPUT,@payload;
 INSERT #pending SELECT @pk,@qs,@rc,@la,@payload,typ,doc,ds,modified,mode,wh,source_ref,legacy_ref,CASE WHEN @qs='QUEUED' OR @la IS NULL THEN CONVERT(datetime,'19000101',112) ELSE DATEADD(minute,CASE @rc WHEN 1 THEN 1 WHEN 2 THEN 5 WHEN 3 THEN 15 ELSE 60 END,@la) END FROM OPENXML(@handle,'/source',1) WITH(typ varchar(20),doc varchar(140),ds int,modified datetime,mode varchar(140),wh varchar(140),source_ref varchar(140),legacy_ref varchar(140));
 IF @@ROWCOUNT<>1 BEGIN EXEC sp_xml_removedocument @handle; SET @handle=NULL; RAISERROR('Invalid durable queue payload.',16,1); END;
 EXEC sp_xml_removedocument @handle; SET @handle=NULL;
 FETCH NEXT FROM decodeq INTO @pk,@qs,@rc,@la,@payload;
END; CLOSE decodeq; DEALLOCATE decodeq;
SELECT TOP (@MaxDispatch) p.*,
 CASE WHEN SourceStatus=2 THEN CASE SourceType WHEN 'OR' THEN 10 WHEN 'CM' THEN 11 WHEN 'DM' THEN 11 WHEN 'SR' THEN 12 WHEN 'SI' THEN 13 WHEN 'DR' THEN 14 WHEN 'SO' THEN 15 ELSE 19 END ELSE CASE SourceType WHEN 'SO' THEN 20 WHEN 'DR' THEN 21 WHEN 'SI' THEN 22 WHEN 'CM' THEN 23 WHEN 'SR' THEN 24 WHEN 'DM' THEN 25 WHEN 'OR' THEN 26 ELSE 29 END END SequenceNo
 INTO #due FROM #pending p WHERE NextAttempt<=@now AND RetryCount<5
 ORDER BY CASE WHEN SourceStatus=2 THEN CASE SourceType WHEN 'OR' THEN 10 WHEN 'CM' THEN 11 WHEN 'DM' THEN 11 WHEN 'SR' THEN 12 WHEN 'SI' THEN 13 WHEN 'DR' THEN 14 WHEN 'SO' THEN 15 ELSE 19 END ELSE CASE SourceType WHEN 'SO' THEN 20 WHEN 'DR' THEN 21 WHEN 'SI' THEN 22 WHEN 'CM' THEN 23 WHEN 'SR' THEN 24 WHEN 'DM' THEN 25 WHEN 'OR' THEN 26 ELSE 29 END END,NextAttempt,SourceModified,QueueKey;
IF @Post=0 BEGIN
 SELECT Status,COUNT(*) Documents FROM dbo.tEDITransaction WHERE IntegrationName=@queue GROUP BY Status;
 SELECT SyncedSnapshot ScanCheckpoint FROM dbo.tEDITransaction WHERE IntegrationName=@control AND DocumentNo='SCAN_CHECKPOINT';
 SELECT QueueKey,SourceType,SourceDoc,SourceStatus,QueueStatus,RetryCount,NextAttempt,SequenceNo FROM #due ORDER BY SequenceNo,NextAttempt,SourceModified,QueueKey;
 SELECT 'QUEUE_RUN_PREVIEW' EDIAction,(SELECT COUNT(*) FROM #due) DueDocuments,(SELECT COUNT(*) FROM #pending WHERE NextAttempt>@now) BackoffDocuments,0 Attempted;
 EXEC sys.sp_releaseapplock @Resource='EDI_LIVE_QUEUE_MC',@LockOwner='Session'; RETURN;
END;
CREATE TABLE #results(QueueKey varchar(140),Outcome varchar(20),RetryCount int,Message nvarchar(2048));
DECLARE @key varchar(140),@doc varchar(140),@typ varchar(20),@ds int,@mode varchar(140),@wh varchar(140),@version nvarchar(max),@retry int,@outcome varchar(20),@msg nvarchar(2048),@integration varchar(50),@result int;
DECLARE runq CURSOR LOCAL FAST_FORWARD FOR SELECT QueueKey,SourceDoc,SourceType,SourceStatus,Mode,Warehouse,SyncedSnapshot,RetryCount FROM #due ORDER BY SequenceNo,NextAttempt,SourceModified,QueueKey;
OPEN runq; FETCH NEXT FROM runq INTO @key,@doc,@typ,@ds,@mode,@wh,@version,@retry;
WHILE @@FETCH_STATUS=0 BEGIN
 SET @msg=NULL; SET @outcome=NULL; SET @result=NULL;
 SET @integration=CASE @typ WHEN 'SO' THEN 'SalesOrder_MC_LIVE' WHEN 'DR' THEN 'DeliveryNote_MC_LIVE' WHEN 'SI' THEN 'SalesInvoice_MC_LIVE' WHEN 'CM' THEN 'CreditMemo_MC_LIVE' WHEN 'SR' THEN 'SalesReturn_MC_LIVE' WHEN 'DM' THEN 'DebitMemo_MC_LIVE' WHEN 'OR' THEN CASE @mode WHEN 'Cash' THEN 'PaymentEntry_MC_LIVE' WHEN 'Cheque' THEN 'PaymentEntryCheque_MC_LIVE' END END;
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName=@batch AND Enabled=1 AND PilotOrder IS NULL) BREAK;
 IF @integration IS NULL OR @typ NOT IN ('SO','DR','SI','CM','SR','DM','OR') OR @ds NOT IN (1,2) OR (@ds=1 AND @typ='OR' AND ISNULL(@mode,'') NOT IN ('Cash','Cheque')) BEGIN SET @outcome='REVIEW'; SET @msg='Writer not approved for durable queue dispatch.'; END
 ELSE IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName=@integration AND Enabled=1) BEGIN SET @outcome='RETRY'; SET @msg='Writer setting disabled.'; END
 ELSE BEGIN
 BEGIN TRY
 SELECT @doc DispatchDocument,@typ DocumentType;
 IF @ds=2 EXEC @result=dbo.sp_EDI_EG_UpdateCancelledDocument_Live @DocumentType=@typ,@SourceDocument=@doc,@Post=1;
 ELSE IF @typ='SO' EXEC @result=dbo.sp_EDI_EG_SalesOrder_Live @SalesOrder=@doc,@LegacyWarehouse='MULTI',@LegacyLocation='H',@Post=1;
 ELSE IF @typ='DR' EXEC @result=dbo.sp_EDI_EG_DeliveryNote_Live @DRNo=@doc,@Post=1;
 ELSE IF @typ='SI' EXEC @result=dbo.sp_EDI_EG_SalesInvoice_Live @SalesInvoice=@doc,@Post=1;
 ELSE IF @typ='CM' EXEC @result=dbo.sp_EDI_EG_CreditMemo_Live @CreditNote=@doc,@Post=1;
 ELSE IF @typ='SR' EXEC @result=dbo.sp_EDI_EG_SalesReturn_Live @CreditNote=@doc,@Post=1;
 ELSE IF @typ='DM' EXEC @result=dbo.sp_EDI_EG_DebitMemo_Live @JournalEntry=@doc,@Post=1;
 ELSE IF @typ='OR' BEGIN
 -- Special deductions and unsupported collection routes remain review items until mapping release.
 EXEC @result=dbo.sp_EDI_EG_CreateReceipt_Live @PaymentEntry=@doc,@Post=1;
 END;
 ELSE RAISERROR('Writer not approved.',16,1);
 IF @ds=1 AND @typ IN ('CM','SR') AND @result=10 BEGIN
  EXEC @result=dbo.sp_EDI_EG_SyncCreditApplications_Live @CreditNote=@doc,@Post=1;
 END;
 IF @result=10 AND EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo=@doc AND Status='Synced' AND ((@ds=2 AND LastAction='CANCEL') OR (@ds=1 AND LastAction IN ('INSERT','UPDATE')))) AND (@ds=2 OR @typ NOT IN ('CM','SR') OR EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='CreditApplications_MC_LIVE' AND DocumentNo=@doc AND Status='Synced' AND LastAction IN ('UPDATE','SKIP'))) SET @outcome='DONE';
 ELSE IF @typ='OR' AND @ds=1 AND @result=21 BEGIN SET @outcome='REVIEW'; SET @msg='WAIT_DM'; END
 ELSE BEGIN SET @outcome='REVIEW'; SET @msg='Current invocation did not confirm success; inspect writer result.'; END;
 END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @outcome='RETRY'; SET @msg=ERROR_MESSAGE(); END CATCH;
 END;
 IF @outcome='RETRY' BEGIN SET @retry=@retry+1; IF @retry>=5 SET @outcome='REVIEW'; END;
 IF @outcome='DONE' SET @retry=0;
 BEGIN TRANSACTION;
 UPDATE dbo.tEDITransaction SET Status=@outcome,RetryCount=@retry,LastAttemptDate=GETDATE(),LastSyncDate=CASE WHEN @outcome='DONE' THEN GETDATE() ELSE NULL END,ErrorMessage=@msg WHERE IntegrationName=@queue AND DocumentNo=@key AND CONVERT(varbinary(max),SyncedSnapshot)=CONVERT(varbinary(max),@version);
 IF @@ROWCOUNT<>1 RAISERROR('Queue version changed unexpectedly; replay required.',16,1);
 IF @integration IS NOT NULL INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@integration,@doc,'DISPATCH',CASE WHEN @outcome='DONE' THEN 'WRITER_RETURNED' WHEN @outcome='RETRY' THEN 'WRITER_ERROR' ELSE 'TRACE_REVIEW' END,GETDATE(),ISNULL(@msg,'Queue writer returned with matching trace.'));
 COMMIT;
 INSERT #results VALUES(@key,@outcome,@retry,@msg);
 FETCH NEXT FROM runq INTO @key,@doc,@typ,@ds,@mode,@wh,@version,@retry;
END;
CLOSE runq; DEALLOCATE runq;
SELECT * FROM #results ORDER BY QueueKey;
SELECT 'QUEUE_RUN' EDIAction,COUNT(*) Attempted FROM #results;
EXEC sys.sp_releaseapplock @Resource='EDI_LIVE_QUEUE_MC',@LockOwner='Session';
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; IF @handle IS NOT NULL EXEC sp_xml_removedocument @handle; EXEC sys.sp_releaseapplock @Resource='EDI_LIVE_QUEUE_MC',@LockOwner='Session'; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END