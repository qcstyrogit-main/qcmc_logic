CREATE PROCEDURE dbo.sp_EDI_CreditMemo_Live @CreditNote varchar(140), @Post bit=0 AS
BEGIN
 SET NOCOUNT ON; SET XACT_ABORT ON;
 IF DB_NAME()<>'ARIS' OR @CreditNote IS NULL OR @CreditNote NOT LIKE 'ACC-SINV-%' OR @CreditNote LIKE '%[^A-Za-z0-9-]%' OR @Post IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid credit memo pilot identity or transaction.',16,1); RETURN; END;
 DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@cust char(5),@sm char(2),@si varchar(10),@source varchar(140),@cm varchar(10),@amt decimal(22,2),@dt datetime,@created datetime,@ar nvarchar(140),@status int,@lock int,@err nvarchar(2048);
 SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
 CREATE TABLE #src(company nvarchar(140),cust varchar(140),ds int,isret int,stock int,selfout int,grand decimal(28,9),outstanding decimal(28,9),posting datetime,created datetime,original varchar(140),legacysi varchar(140),originalstatus int,ar nvarchar(140),sle int,physical int,itemcount int,original_wh varchar(140));
 SET @r=N'SELECT s.company,c.custom_legacy_qc_code,s.docstatus,s.is_return,s.update_stock,s.update_outstanding_for_self,s.grand_total,s.outstanding_amount,s.posting_date,s.creation,o.name,o.custom_invoice_number,o.docstatus,s.debit_to,(SELECT COUNT(*) FROM '+@db+N'tabStock Ledger Entry'+NCHAR(96)+N' x WHERE x.voucher_type=''Sales Invoice'' AND x.voucher_no=s.name AND x.is_cancelled=0),(SELECT COUNT(*) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i JOIN '+@db+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent=s.name AND d.is_return=1),(SELECT COUNT(*) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i WHERE i.parent=s.name),o.set_warehouse FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against AND o.company=s.company AND o.customer=s.customer AND o.is_return=0 JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@CreditNote+'''';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #src EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #src)<>1 OR EXISTS(SELECT 1 FROM #src WHERE company<>N'QC Styropackaging Corporation' OR ds<>1 OR isret<>1 OR stock<>0 OR selfout<>1 OR grand>=0 OR grand<>ROUND(grand,2) OR outstanding<>grand OR originalstatus<>1 OR sle<>0 OR physical<>0 OR itemcount<1 OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR ISNULL(LEN(legacysi),0) NOT BETWEEN 1 AND 10) BEGIN RAISERROR('Only submitted unapplied amount-only credit with original invoice link is supported.',16,1); RETURN; END;
 SELECT @cust=cust,@si=legacysi,@source=original,@amt=-grand,@dt=posting,@created=created,@ar=ar FROM #src;
 CREATE TABLE #gl(account nvarchar(140),debit decimal(28,9),credit decimal(28,9));
 SET @r=N'SELECT account,CAST(SUM(debit) AS DECIMAL(28,9)),CAST(SUM(credit) AS DECIMAL(28,9)) FROM '+@db+N'tabGL Entry'+NCHAR(96)+N' WHERE voucher_type=''Sales Invoice'' AND voucher_no='''+@CreditNote+''' AND is_cancelled=0 GROUP BY account';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #gl EXEC sp_executesql @q;
 CREATE TABLE #ple(typ varchar(140),doc varchar(140),amount decimal(28,9));
 SET @r=N'SELECT against_voucher_type,against_voucher_no,amount FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Sales Invoice'' AND voucher_no='''+@CreditNote+''' AND delinked=0';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #ple)<>1 OR NOT EXISTS(SELECT 1 FROM #ple WHERE typ='Sales Invoice' AND doc=@CreditNote AND amount=-@amt) OR (SELECT COUNT(*) FROM #gl WHERE account=@ar)<>1 OR NOT EXISTS(SELECT 1 FROM #gl WHERE account=@ar AND debit=0 AND credit=@amt) OR EXISTS(SELECT 1 FROM #gl g WHERE account<>@ar AND (debit<=0 OR credit<>0 OR debit<>ROUND(debit,2) OR (SELECT COUNT(*) FROM dbo.tEDIReceivableAccountMap m JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE m.SourceAccount=g.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM')<>1)) OR (SELECT SUM(debit) FROM #gl WHERE account<>@ar)<>@amt RAISERROR('GL/PLE or approved credit memo account mapping mismatch.',16,1);
 CREATE TABLE #detail(acct char(10) PRIMARY KEY,descr char(50),amt decimal(22,2));
 INSERT #detail SELECT m.LegacyAccount,c.cAcctName,SUM(g.debit) FROM #gl g JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=g.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM' JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE g.account<>@ar GROUP BY m.LegacyAccount,c.cAcctName;
 IF NOT EXISTS(SELECT 1 FROM #detail) OR (SELECT SUM(amt) FROM #detail)<>@amt RAISERROR('Credit memo detail mismatch.',16,1);

 DECLARE @wh char(5),@sourcewh varchar(140),@ready bit,@tracked bit,@resource nvarchar(255);
 SELECT @sourcewh=original_wh FROM #src;
 EXEC dbo.sp_EDI_ResolveFGWarehouse @SourceWarehouse=@sourcewh,@LegacyWarehouse=@wh OUTPUT,@LegacyCustomer=@cust;
 IF @wh IS NULL BEGIN RAISERROR('Original invoice warehouse requires explicit routing.',16,1); RETURN; END;
 SET @tracked=0; SET @ready=0;
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@source AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si)
 AND (SELECT COUNT(*) FROM dbo.tSIHed WHERE cSINo=@si AND cCustCode=@cust AND cstatus='ACTIVE' AND cSItype='CH' AND cWHCode=@wh AND ISNULL(isFOB,0)=0)=1 SET @tracked=1;
 SELECT @sm=cSMCode FROM dbo.tSIHed WHERE cSINo=@si AND cCustCode=@cust;
 IF EXISTS(SELECT 1 FROM dbo.tEDISettings s WHERE s.IntegrationName='CreditMemo_QC_LIVE' AND s.Enabled=1 AND @dt>=s.CutoverDate AND s.SourceWarehouse=@sourcewh AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tSIHed h JOIN dbo.tDRHed d ON d.cDRNo=h.cDRNo WHERE h.cSINo=@si AND d.cSONo=s.PilotOrder))) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
 IF @Post=0 BEGIN SELECT 'PREVIEW' EDIAction,@CreditNote SourceCredit,@si OriginalSI,@amt CreditAmount,@wh Warehouse,@tracked TrackedOriginalSI,@ready PostingEnabled; SELECT * FROM #detail; RETURN; END;
 IF @ready<>1 OR @tracked<>1 BEGIN RAISERROR('Live memo posting disabled, exempt identity or untracked original invoice.',16,1); RETURN; END;
 BEGIN TRY
 BEGIN TRANSACTION;
 EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('Receipt lock unavailable.',16,1);
 SET @resource='EDI_LIVE_SI_'+UPPER(@si);
 EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('Invoice lock unavailable.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings s WITH(UPDLOCK,HOLDLOCK) WHERE s.IntegrationName='CreditMemo_QC_LIVE' AND s.Enabled=1 AND @dt>=s.CutoverDate AND s.SourceWarehouse=@sourcewh AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tSIHed h JOIN dbo.tDRHed d ON d.cDRNo=h.cDRNo WHERE h.cSINo=@si AND d.cSONo=s.PilotOrder))) RAISERROR('Live credit memo posting disabled.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@source AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) OR (SELECT COUNT(*) FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@si AND cCustCode=@cust AND cstatus='ACTIVE' AND cSItype='CH' AND cWHCode=@wh AND ISNULL(isFOB,0)=0)<>1 RAISERROR('Tracked original invoice mismatch.',16,1);
 DECLARE @beforePaid decimal(22,2),@beforePDC decimal(22,2),@beforeCWT decimal(22,2);
 SELECT @sm=cSMCode,@beforePaid=nPaidAmt,@beforePDC=nPDCamt,@beforeCWT=nEVAT FROM dbo.tSIHed WHERE cSINo=@si;
 IF EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Sales Invoice' AND SourceDocumentNo=@CreditNote AND (LegacyDocType<>'CM' OR SourceDetailKey<>'')) RAISERROR('Credit already mapped differently.',16,1);
 CREATE TABLE #num(LegacyDocumentNo varchar(10),EDIAction varchar(20));
 INSERT #num EXEC dbo.sp_EDI_ReserveReceivableNumber @SourceCompany=N'QC Styropackaging Corporation',@SourceDocType='LIVE:Sales Invoice',@SourceDocumentNo=@CreditNote,@LegacyDocType='CM',@Reserve=1;
 SELECT @cm=LegacyDocumentNo FROM #num;
 IF @cm IS NULL OR EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@cm AND (SourceCompany<>N'QC Styropackaging Corporation' OR SourceDocType<>'LIVE:Sales Invoice' OR SourceDocumentNo<>@CreditNote OR SourceDetailKey<>'' OR LegacyDocType<>'CM')) RAISERROR('Credit memo ownership mismatch.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@cm)
BEGIN
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='CreditMemo_QC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND SyncedSnapshot=@cm+'|'+@si) OR (SELECT COUNT(*) FROM dbo.tDMCMHed WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@cm AND cMemoType='CM' AND cCustCode=@cust AND cSMCode=@sm AND nAmtPaid=0 AND ISNULL(nPDCamt,0)=0 AND cstatus='ACTIVE' AND dMemoDate=@dt AND cuserid='EDI')<>1 OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@cm) OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='CM' AND cDocNo=@cm) RAISERROR('Memo identity or applications require review.',16,1);
DECLARE @oldDetail nvarchar(max),@newDetail nvarchar(max),@priorDetail nvarchar(max),@dAcct char(10),@dDesc char(50),@dAmt decimal(22,2),@dAction varchar(10);
SELECT @oldDetail=CONVERT(nvarchar(max),(SELECT RTRIM(cAcctCode) acct,RTRIM(cAcctName) descr,nAmt amt FROM dbo.tDMCMDet WHERE cMemoNo=@cm ORDER BY cAcctCode FOR XML RAW('line'),ROOT('details'),TYPE));
SELECT @priorDetail=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='MemoDetails_QC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced';
IF @priorDetail IS NULL OR @priorDetail<>@oldDetail RAISERROR('Prior memo detail snapshot missing or legacy drift.',16,1);
DECLARE delta CURSOR LOCAL FAST_FORWARD FOR SELECT COALESCE(x.acct,d.cAcctCode),x.descr,x.amt,CASE WHEN x.acct IS NULL THEN 'DELETE' WHEN d.cAcctCode IS NULL THEN 'INSERT' ELSE 'UPDATE' END FROM #detail x FULL OUTER JOIN (SELECT cAcctCode,cAcctName,nAmt FROM dbo.tDMCMDet WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@cm) d ON d.cAcctCode=x.acct WHERE x.acct IS NULL OR d.cAcctCode IS NULL OR d.nAmt<>x.amt OR RTRIM(d.cAcctName)<>RTRIM(x.descr) ORDER BY CASE WHEN x.acct IS NULL THEN 0 ELSE 1 END,COALESCE(x.acct,d.cAcctCode);
OPEN delta; FETCH NEXT FROM delta INTO @dAcct,@dDesc,@dAmt,@dAction;
WHILE @@FETCH_STATUS=0 BEGIN
IF @dAction='DELETE' DELETE dbo.tDMCMDet WHERE cMemoNo=@cm AND cAcctCode=@dAcct;
ELSE IF @dAction='UPDATE' UPDATE dbo.tDMCMDet SET cAcctName=@dDesc,nAmt=@dAmt WHERE cMemoNo=@cm AND cAcctCode=@dAcct;
ELSE INSERT dbo.tDMCMDet(cMemoNo,cAcctCode,cAcctName,nAmt) VALUES(@cm,@dAcct,@dDesc,@dAmt);
IF @@ROWCOUNT<>1 RAISERROR('Memo detail delta row mismatch.',16,1);
FETCH NEXT FROM delta INTO @dAcct,@dDesc,@dAmt,@dAction;
END;
CLOSE delta; DEALLOCATE delta;
IF NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@cm AND nTotalAmt=@amt) OR (SELECT COUNT(*) FROM dbo.tDMCMDet WHERE cMemoNo=@cm)<>(SELECT COUNT(*) FROM #detail) OR EXISTS(SELECT 1 FROM #detail x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDMCMDet d WHERE d.cMemoNo=@cm AND d.cAcctCode=x.acct AND d.nAmt=x.amt AND RTRIM(d.cAcctName)=RTRIM(x.descr))) RAISERROR('Native memo result mismatch.',16,1);
SELECT @newDetail=CONVERT(nvarchar(max),(SELECT RTRIM(cAcctCode) acct,RTRIM(cAcctName) descr,nAmt amt FROM dbo.tDMCMDet WHERE cMemoNo=@cm ORDER BY cAcctCode FOR XML RAW('line'),ROOT('details'),TYPE));
IF @newDetail<>@oldDetail BEGIN
UPDATE dbo.tEDITransaction SET SyncedSnapshot=@newDetail,LastAction='UPDATE',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName='MemoDetails_QC_LIVE' AND DocumentNo=@CreditNote;
UPDATE dbo.tEDITransaction SET LastAction='UPDATE',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName='CreditMemo_QC_LIVE' AND DocumentNo=@CreditNote;
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('CreditMemo_QC_LIVE',@CreditNote,'UPDATE','Synced',GETDATE(),'Native memo detail delta');
END;
COMMIT; SELECT CASE WHEN @newDetail=@oldDetail THEN 'SKIP' ELSE 'UPDATE' END EDIAction,@cm LegacyMemo; RETURN 10;
END;
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='CreditMemo_QC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced') OR EXISTS(SELECT 1 FROM dbo.tDMCMHed_EDI WHERE cMemoNo=@cm) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet WHERE cMemoNo=@cm) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@cm) OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='CM' AND cDocNo=@cm) RAISERROR('Missing tracked memo or orphan details.',16,1);
 INSERT dbo.tDMCMHed(cMemoNo,dMemoDate,cMemoType,cCustCode,cSMCode,cRemarks,cAcctCode,nTotalAmt,nAmtPaid,nPDCamt,cUserid,dentry,cstatus) VALUES(@cm,@dt,'CM',@cust,@sm,'ERP credit '+@CreditNote+' against '+@si,NULL,0,0,0,'EDI',@created,'ACTIVE');
 DECLARE @acct char(10),@desc char(50),@lineamt decimal(22,2);
 DECLARE lines CURSOR LOCAL FAST_FORWARD FOR SELECT acct,descr,amt FROM #detail ORDER BY acct;
 OPEN lines; FETCH NEXT FROM lines INTO @acct,@desc,@lineamt;
 WHILE @@FETCH_STATUS=0 BEGIN
 INSERT dbo.tDMCMDet(cMemoNo,cAcctCode,cAcctName,nAmt) VALUES(@cm,@acct,@desc,@lineamt);
 FETCH NEXT FROM lines INTO @acct,@desc,@lineamt;
 END;
 CLOSE lines; DEALLOCATE lines;
 IF NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@cm AND nTotalAmt=@amt AND nAmtPaid=0 AND nPDCamt=0 AND cstatus='ACTIVE') OR (SELECT COUNT(*) FROM dbo.tDMCMDet WHERE cMemoNo=@cm)<>(SELECT COUNT(*) FROM #detail) OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si AND nPaidAmt=@beforePaid AND nPDCamt=@beforePDC AND nEVAT=@beforeCWT) RAISERROR('Native credit memo result mismatch.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='CreditMemo_QC_LIVE' AND DocumentNo=@CreditNote) UPDATE dbo.tEDITransaction SET SyncedSnapshot=@cm+'|'+@si,LastAction='INSERT',Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='CreditMemo_QC_LIVE' AND DocumentNo=@CreditNote;
 ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('CreditMemo_QC_LIVE',@CreditNote,@cm+'|'+@si,'INSERT','Synced',GETDATE(),GETDATE(),0);
 INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('CreditMemo_QC_LIVE',@CreditNote,'INSERT','Synced',GETDATE(),'Native trigger-backed unapplied credit memo');
 DECLARE @initialDetail nvarchar(max);
SELECT @initialDetail=CONVERT(nvarchar(max),(SELECT RTRIM(cAcctCode) acct,RTRIM(cAcctName) descr,nAmt amt FROM dbo.tDMCMDet WHERE cMemoNo=@cm ORDER BY cAcctCode FOR XML RAW('line'),ROOT('details'),TYPE));
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='MemoDetails_QC_LIVE' AND DocumentNo=@CreditNote) RAISERROR('Unexpected memo detail snapshot.',16,1);
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('MemoDetails_QC_LIVE',@CreditNote,@initialDetail,'INSERT','Synced',GETDATE(),GETDATE(),0);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='CreditApplications_QC_LIVE' AND DocumentNo=@CreditNote) RAISERROR('Unexpected credit application snapshot.',16,1);
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('CreditApplications_QC_LIVE',@CreditNote,N'<applications/>','INSERT','Synced',GETDATE(),GETDATE(),0);
COMMIT; SELECT 'INSERT' EDIAction,@cm LegacyCM; RETURN 10;
 END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END