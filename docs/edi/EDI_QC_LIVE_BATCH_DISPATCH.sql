CREATE PROCEDURE dbo.sp_EDI_DispatchLiveBatch @FromModified datetime,@ToModified datetime,@MaxPerType int=200,@MaxDispatch int=20,@Post bit=0 AS
BEGIN
SET NOCOUNT ON;
IF @Post IS NULL OR @MaxDispatch IS NULL OR @MaxDispatch NOT BETWEEN 1 AND 100 OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid dispatch parameters or ambient transaction.',16,1); RETURN; END;
-- Separate production authorization gate. No setting is created or enabled by this procedure.
IF @Post=1 AND (NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName='LiveBatch_QC_LIVE' AND Enabled=1 AND PilotOrder IS NULL) OR LOWER(SYSTEM_USER) IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs')) BEGIN RAISERROR('Live batch posting is disabled or execution identity exempt.',16,1); RETURN; END;
IF DB_NAME()<>'ARIS' OR @FromModified IS NULL OR @ToModified IS NULL OR @FromModified>=@ToModified OR DATEDIFF(day,@FromModified,@ToModified)>7 OR @MaxPerType IS NULL OR @MaxPerType NOT BETWEEN 1 AND 1000 BEGIN RAISERROR('Specify a bounded modified-time window of at most seven days and limit 1 to 1000.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@f varchar(19),@t varchar(19),@lim varchar(12),@filter nvarchar(500);
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
SET @f=CONVERT(varchar(19),@FromModified,120); SET @t=CONVERT(varchar(19),@ToModified,120); SET @lim=CONVERT(varchar(12),@MaxPerType+1);
SET @filter=N' AND s.company=''QC Styropackaging Corporation'' AND s.modified>='''+@f+''' AND s.modified<'''+@t+''' ORDER BY s.modified,s.name LIMIT '+@lim;
CREATE TABLE #q(SourceType varchar(20),DocumentNo varchar(140),SourceStatus int,Modified datetime,Warehouse varchar(140),LegacyNo varchar(140),SourceRef varchar(140),LegacyRef varchar(140),Mode varchar(140),ReferenceCount int);
SET @r=N'SELECT ''SO'',s.name,s.docstatus,s.modified,s.set_warehouse,s.name,NULL,NULL,s.status,0 FROM '+@db+N'tabSales Order'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.is_return=1,''RETURN_DN'',''DR''),s.name,s.docstatus,s.modified,s.set_warehouse,s.custom_dr_number,IF(s.is_return=1,s.return_against,(SELECT MIN(i.against_sales_order) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name)),NULL,NULL,(SELECT COUNT(DISTINCT NULLIF(i.against_sales_order,'''')) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabDelivery Note'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT CASE WHEN s.is_return=0 THEN ''SI'' WHEN s.update_stock=1 OR EXISTS(SELECT 1 FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i JOIN '+@db+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent=s.name AND d.is_return=1) THEN ''SR'' ELSE ''CM'' END,s.name,s.docstatus,s.modified,IF(s.is_return=1,COALESCE(o.set_warehouse,s.set_warehouse),s.set_warehouse),s.custom_invoice_number,s.return_against,s.custom_delivery_number,NULL,0 FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT ''OR'',s.name,s.docstatus,s.modified,(SELECT MIN(i.set_warehouse) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),NULL,(SELECT MIN(r.reference_name) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name),(SELECT MIN(i.custom_invoice_number) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),s.mode_of_payment,(SELECT COUNT(*) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name) FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' s WHERE s.payment_type=''Receive'''+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.voucher_type=''Debit Note'',''DM'',''JE_CREDIT''),s.name,s.docstatus,s.modified,NULL,NULL,NULL,NULL,s.voucher_type,0 FROM '+@db+N'tabJournal Entry'+NCHAR(96)+N' s WHERE s.voucher_type IN (''Debit Note'',''Credit Note'')'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;

-- A full family window must fit; never discard the extra sentinel row or advance a checkpoint on overflow.
IF EXISTS(SELECT 1 FROM #q GROUP BY CASE WHEN SourceType IN ('DR','RETURN_DN') THEN 'DN' WHEN SourceType IN ('SI','CM','SR') THEN 'SI' WHEN SourceType IN ('DM','JE_CREDIT') THEN 'JE' ELSE SourceType END HAVING COUNT(*)>@MaxPerType)
BEGIN SELECT 'WINDOW_OVERFLOW' EDIAction,@FromModified FromModified,@ToModified ToModified,@MaxPerType MaxPerType; RETURN; END;
SELECT q.*,CASE SourceType WHEN 'SO' THEN 'SalesOrder_QC_LIVE' WHEN 'DR' THEN 'DeliveryNote_QC_LIVE' WHEN 'SI' THEN 'SalesInvoice_QC_LIVE' WHEN 'CM' THEN 'CreditMemo_QC_LIVE' WHEN 'SR' THEN 'SalesReturn_QC_LIVE' WHEN 'OR' THEN CASE Mode WHEN 'Cash' THEN 'PaymentEntry_QC_LIVE' WHEN 'Cheque' THEN 'PaymentEntryCheque_QC_LIVE' END WHEN 'DM' THEN 'DebitMemo_QC_LIVE' END IntegrationName,
CASE WHEN SourceType IN ('SO','DR','SI') THEN LegacyNo WHEN SourceType IN ('OR','CM','SR','DM') THEN (SELECT MAX(m.LegacyDocumentNo) FROM dbo.tEDIReceivableDocumentMap m WHERE m.SourceCompany=N'QC Styropackaging Corporation' AND m.SourceDocType=CASE q.SourceType WHEN 'OR' THEN 'LIVE:Payment Entry' WHEN 'DM' THEN 'LIVE:Journal Entry' ELSE 'LIVE:Sales Invoice' END AND m.SourceDocumentNo=q.DocumentNo COLLATE DATABASE_DEFAULT AND m.LegacyDocType=q.SourceType AND (q.SourceType='SR' OR m.SourceDetailKey='')) END MappedNo,
CASE WHEN SourceStatus=2 THEN CASE SourceType WHEN 'OR' THEN 10 WHEN 'CM' THEN 11 WHEN 'SR' THEN 12 WHEN 'SI' THEN 13 WHEN 'DR' THEN 14 WHEN 'SO' THEN 15 ELSE 19 END ELSE CASE SourceType WHEN 'SO' THEN 20 WHEN 'DR' THEN 21 WHEN 'SI' THEN 22 WHEN 'CM' THEN 23 WHEN 'SR' THEN 24 WHEN 'OR' THEN 25 WHEN 'DM' THEN 26 ELSE 29 END END SequenceNo
INTO #work FROM #q q;
SELECT w.*,t.LastAction,t.Status TrackingStatus,t.LastSyncDate,
CASE WHEN w.SourceType IN ('SO','DR','SI','CM','SR','OR') AND w.SourceStatus=2 THEN 'sp_EDI_UpdateCancelledDocument_Live'
 WHEN w.SourceType='SO' THEN 'sp_EDI_SalesOrder_Live' WHEN w.SourceType='DR' THEN 'sp_EDI_DeliveryNote_Live' WHEN w.SourceType='SI' THEN 'sp_EDI_SalesInvoice_Live' WHEN w.SourceType='CM' THEN 'sp_EDI_CreditMemo_Live' WHEN w.SourceType='SR' THEN 'sp_EDI_SalesReturn_Live' WHEN w.SourceType='OR' AND w.Mode='Cash' THEN 'sp_EDI_PaymentEntryCash_Live' WHEN w.SourceType='OR' AND w.Mode='Cheque' THEN 'sp_EDI_PaymentEntryCheque_Live' END ProcedureName,
CASE WHEN EXISTS(SELECT 1 FROM dbo.tEDISettings s WHERE s.IntegrationName=w.IntegrationName COLLATE DATABASE_DEFAULT AND s.Enabled=1) THEN 1 ELSE 0 END IntegrationEnabled
INTO #plan FROM #work w LEFT JOIN dbo.tEDITransaction t ON t.IntegrationName=w.IntegrationName COLLATE DATABASE_DEFAULT AND t.DocumentNo=w.DocumentNo COLLATE DATABASE_DEFAULT;
SELECT p.*,
CASE
WHEN SourceStatus=0 THEN 'DRAFT'
WHEN SourceType='RETURN_DN' THEN 'LINKED_CREDIT_REQUIRED'
WHEN SourceType IN ('DM','JE_CREDIT') THEN 'MEMO_SOURCE_REVIEW'
WHEN SourceStatus=2 AND TrackingStatus IS NULL THEN 'UNTRACKED_CANCELLED'
WHEN SourceStatus=2 AND LastAction='CANCEL' THEN 'CANCELLATION_REPLAY'
WHEN SourceStatus=2 AND ProcedureName IS NOT NULL THEN 'CANCEL_PREVIEW'
WHEN SourceStatus<>1 THEN 'SOURCE_STATUS_REVIEW'
WHEN ISNULL(Warehouse,'') NOT IN ('FG - EDSA','FG - Guyong','FG - Sta. Clara') THEN 'WAREHOUSE_REVIEW'
WHEN SourceType='SO' AND Warehouse NOT IN ('FG - EDSA','FG - Guyong') THEN 'SO_ROUTE_REVIEW'
WHEN SourceType='DR' AND (ReferenceCount<>1 OR ISNULL(LEN(LegacyNo),0) NOT BETWEEN 1 AND 10 OR ISNULL(SourceRef,'')='') THEN 'DR_REFERENCE_REVIEW'
WHEN SourceType='SI' AND (ISNULL(LEN(LegacyNo),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(LegacyRef),0) NOT BETWEEN 1 AND 10) THEN 'SI_REFERENCE_REVIEW'
WHEN ProcedureName IS NULL OR OBJECT_ID('dbo.'+ProcedureName,'P') IS NULL THEN 'WRITER_NOT_INSTALLED'
WHEN SourceType='OR' AND (ReferenceCount<>1 OR Warehouse<>'FG - EDSA') THEN 'RECEIPT_REFERENCE_OR_ROUTE_REVIEW'
WHEN SourceType='OR' AND NOT EXISTS(SELECT 1 FROM dbo.tEDIReceivableModeMap m WHERE m.SourceMode=p.Mode COLLATE DATABASE_DEFAULT AND m.Enabled=1) THEN 'PAYMENT_MODE_DISABLED'

WHEN SourceType='DR' AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesOrder_QC_LIVE' AND x.DocumentNo=p.SourceRef COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE')) THEN 'WAIT_SO'
WHEN SourceType='SI' AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='DeliveryNote_QC_LIVE' AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE') AND LEFT(x.SyncedSnapshot,CHARINDEX('|',x.SyncedSnapshot+'|')-1)=p.LegacyRef COLLATE DATABASE_DEFAULT) THEN 'WAIT_DR'
WHEN SourceType IN ('OR','CM','SR') AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesInvoice_QC_LIVE' AND x.DocumentNo=p.SourceRef COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE')) THEN 'WAIT_SI'
WHEN LastAction='CANCEL' THEN 'CANCELLED_SOURCE_REVIEW'
WHEN TrackingStatus='Synced' THEN 'RECHECK_PREVIEW'
ELSE 'INSERT_PREVIEW' END PlanStatus INTO #result FROM #plan p;

-- The writer independently checks current source data, ownership, route and its own setting.
-- No checkpoint advance: rerun the bounded window until every review and failure is resolved.
CREATE TABLE #dispatchResult(DocumentNo varchar(140),SourceType varchar(20),PlanStatus varchar(40),Result varchar(40),ErrorText nvarchar(2048));
DECLARE @doc varchar(140),@typ varchar(20),@ds int,@mode varchar(140),@planStatus varchar(40),@integration varchar(50),@proc varchar(140),@mapped varchar(140),@enabled int,@msg nvarchar(2048),@result varchar(40),@attempted int,@batchLock int;
SET @attempted=0;
EXEC @batchLock=sys.sp_getapplock @Resource='EDI_LIVE_BATCH_QC',@LockMode='Exclusive',@LockOwner='Session',@LockTimeout=0;
IF @batchLock<0 BEGIN SELECT 'BATCH_BUSY' EDIAction; RETURN; END;
BEGIN TRY
DECLARE dispatch CURSOR LOCAL FAST_FORWARD FOR SELECT DocumentNo,SourceType,SourceStatus,Mode,PlanStatus,IntegrationName,ProcedureName,MappedNo,IntegrationEnabled FROM #result ORDER BY SequenceNo,Modified,DocumentNo;
OPEN dispatch; FETCH NEXT FROM dispatch INTO @doc,@typ,@ds,@mode,@planStatus,@integration,@proc,@mapped,@enabled;
WHILE @@FETCH_STATUS=0 BEGIN
 SET @msg=NULL; SET @result=NULL;
 IF @planStatus NOT IN ('INSERT_PREVIEW','RECHECK_PREVIEW','CANCEL_PREVIEW','CANCELLATION_REPLAY','WAIT_SO','WAIT_DR','WAIT_SI') SET @result=@planStatus;
 ELSE IF @typ='SR' SET @result='RETURN_REVIEW';
 ELSE IF @attempted>=@MaxDispatch SET @result='DISPATCH_LIMIT';
 ELSE IF @Post=1 AND (@enabled<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName='LiveBatch_QC_LIVE' AND Enabled=1 AND PilotOrder IS NULL)) SET @result='POSTING_DISABLED';
 ELSE BEGIN
 SET @attempted=@attempted+1;
 BEGIN TRY
 SELECT @doc DispatchDocument,@typ DocumentType,@Post PostingRequested;
 IF @ds=2 EXEC dbo.sp_EDI_UpdateCancelledDocument_Live @DocumentType=@typ,@SourceDocument=@doc,@Post=@Post;
 ELSE IF @typ='SO' EXEC dbo.sp_EDI_SalesOrder_Live @SalesOrder=@doc,@LegacyWarehouse='GUYON',@LegacyLocation='H',@Post=@Post;
 ELSE IF @typ='DR' EXEC dbo.sp_EDI_DeliveryNote_Live @DRNo=@doc,@Post=@Post;
 ELSE IF @typ='SI' EXEC dbo.sp_EDI_SalesInvoice_Live @SalesInvoice=@doc,@Post=@Post;
 ELSE IF @typ='CM' EXEC dbo.sp_EDI_CreditMemo_Live @CreditNote=@doc,@Post=@Post;
 ELSE IF @typ='OR' AND @mode='Cash' EXEC dbo.sp_EDI_PaymentEntryCash_Live @PaymentEntry=@doc,@Post=@Post;
 ELSE IF @typ='OR' AND @mode='Cheque' EXEC dbo.sp_EDI_PaymentEntryCheque_Live @PaymentEntry=@doc,@Post=@Post;
 ELSE RAISERROR('Writer not approved for dispatch.',16,1);
 SET @result=CASE WHEN @Post=0 THEN 'PREVIEW_RETURNED' ELSE 'WRITER_RETURNED' END;
 -- Do not infer INSERT/UPDATE/SKIP from a void return. Writer result and trace are authoritative.
 IF @Post=1 AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo=@doc AND Status='Synced' AND ((@ds=2 AND LastAction='CANCEL') OR (@ds=1 AND LastAction IN ('INSERT','UPDATE')))) SET @result='TRACE_REVIEW';
 END TRY BEGIN CATCH
 IF XACT_STATE()<>0 ROLLBACK;
 SET @result='WRITER_ERROR'; SET @msg=ERROR_MESSAGE();
 END CATCH;
 IF @Post=1 INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@integration,@doc,'DISPATCH',@result,GETDATE(),ISNULL(@msg,'See writer result and trace; bounded replay remains required.'));
 END;
 INSERT #dispatchResult VALUES(@doc,@typ,@planStatus,@result,@msg);
 FETCH NEXT FROM dispatch INTO @doc,@typ,@ds,@mode,@planStatus,@integration,@proc,@mapped,@enabled;
END;
CLOSE dispatch; DEALLOCATE dispatch;
EXEC sys.sp_releaseapplock @Resource='EDI_LIVE_BATCH_QC',@LockOwner='Session';
SELECT SourceType,Result,COUNT(*) DocumentCount FROM #dispatchResult GROUP BY SourceType,Result ORDER BY SourceType,Result;
SELECT * FROM #dispatchResult ORDER BY DocumentNo;
SELECT CASE WHEN @Post=0 THEN 'PREVIEW_DISPATCH' ELSE 'GATED_DISPATCH' END EDIAction,@attempted Attempted,COUNT(*) Documents,0 CheckpointAdvanced FROM #dispatchResult;
END TRY BEGIN CATCH
IF XACT_STATE()<>0 ROLLBACK;
EXEC sys.sp_releaseapplock @Resource='EDI_LIVE_BATCH_QC',@LockOwner='Session';
SET @msg=ERROR_MESSAGE(); RAISERROR('%s',16,1,@msg);
END CATCH;
END
