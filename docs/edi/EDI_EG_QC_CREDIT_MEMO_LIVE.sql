CREATE PROCEDURE dbo.sp_EDI_EG_CreditMemo_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @CreditNote varchar(140), @Post bit=0 AS
BEGIN
 SET NOCOUNT ON; SET XACT_ABORT ON;
 IF DB_NAME()<>'ARIS' OR @CreditNote IS NULL OR @CreditNote NOT LIKE 'ACC-SINV-%' OR @CreditNote LIKE '%[^A-Za-z0-9-]%' OR @Post IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid credit memo pilot identity or transaction.',16,1); RETURN; END;
 DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@cust char(5),@sm char(2),@si varchar(10),@source varchar(140),@cm varchar(10),@amt decimal(22,2),@dt datetime,@created datetime,@ar nvarchar(140),@status int,@lock int,@err nvarchar(2048);
 SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
 CREATE TABLE #src(company nvarchar(140),cust varchar(140),ds int,isret int,stock int,selfout int,grand decimal(28,9),outstanding decimal(28,9),posting datetime,created datetime,original varchar(140),legacysi varchar(140),originalstatus int,ar nvarchar(140),sle int,physical int,itemcount int,original_wh varchar(140));
 SET @r=N'SELECT s.company,c.custom_legacy_qc_code,s.docstatus,s.is_return,s.update_stock,s.update_outstanding_for_self,s.grand_total,s.outstanding_amount,s.posting_date,s.creation,o.name,o.custom_invoice_number,o.docstatus,s.debit_to,(SELECT COUNT(*) FROM '+@db+N'tabStock Ledger Entry'+NCHAR(96)+N' x WHERE x.voucher_type=''Sales Invoice'' AND x.voucher_no=s.name AND x.is_cancelled=0),(SELECT COUNT(*) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i JOIN '+@db+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent=s.name AND d.is_return=1),(SELECT COUNT(*) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i WHERE i.parent=s.name),o.set_warehouse FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against AND o.company=s.company AND o.customer=s.customer AND o.is_return=0 JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@CreditNote+'''';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #src EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #src)<>1 OR EXISTS(SELECT 1 FROM #src WHERE company<>N'QC Styropackaging Corporation' OR ds<>1 OR isret<>1 OR stock<>0 OR selfout<>1 OR grand>=0 OR grand<>ROUND(grand,2) OR outstanding IS NULL OR outstanding<grand OR outstanding>0 OR outstanding<>ROUND(outstanding,2) OR originalstatus<>1 OR sle<>0 OR physical<>0 OR itemcount<1 OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR ISNULL(LEN(legacysi),0) NOT BETWEEN 1 AND 10) BEGIN RAISERROR('Only submitted amount-only credit with original invoice link is supported.',16,1); RETURN; END;
 SELECT @cust=cust,@si=legacysi,@source=original,@amt=-grand,@dt=posting,@created=created,@ar=ar FROM #src;
 CREATE TABLE #gl(account nvarchar(140),debit decimal(28,9),credit decimal(28,9));
 SET @r=N'SELECT account,CAST(SUM(debit) AS DECIMAL(28,9)),CAST(SUM(credit) AS DECIMAL(28,9)) FROM '+@db+N'tabGL Entry'+NCHAR(96)+N' WHERE voucher_type=''Sales Invoice'' AND voucher_no='''+@CreditNote+''' AND is_cancelled=0 GROUP BY account';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #gl EXEC sp_executesql @q;
 CREATE TABLE #ple(typ varchar(140),doc varchar(140),amount decimal(28,9));
 SET @r=N'SELECT against_voucher_type,against_voucher_no,amount FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Sales Invoice'' AND voucher_no='''+@CreditNote+''' AND delinked=0';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
 IF NOT EXISTS(SELECT 1 FROM #ple) OR EXISTS(SELECT 1 FROM #ple WHERE typ IS NULL OR typ<>'Sales Invoice' OR doc IS NULL OR amount IS NULL OR amount>=0 OR amount<>ROUND(amount,2)) OR (SELECT SUM(amount) FROM #ple)<>-@amt  OR (SELECT COUNT(*) FROM #gl WHERE account=@ar)<>1 OR NOT EXISTS(SELECT 1 FROM #gl WHERE account=@ar AND debit=0 AND credit=@amt) OR EXISTS(SELECT 1 FROM #gl g WHERE account<>@ar AND (debit<=0 OR credit<>0 OR debit<>ROUND(debit,2) OR (SELECT COUNT(*) FROM dbo.tEDIReceivableAccountMap m JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE m.SourceAccount=g.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM')<>1)) OR (SELECT SUM(debit) FROM #gl WHERE account<>@ar)<>@amt RAISERROR('GL/PLE or approved credit memo account mapping mismatch.',16,1);
 CREATE TABLE #detail(acct char(10) PRIMARY KEY,descr char(50),amt decimal(22,2));
 INSERT #detail SELECT m.LegacyAccount,c.cAcctName,SUM(g.debit) FROM #gl g JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=g.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM' JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE g.account<>@ar GROUP BY m.LegacyAccount,c.cAcctName;
 IF NOT EXISTS(SELECT 1 FROM #detail) OR (SELECT SUM(amt) FROM #detail)<>@amt RAISERROR('Credit memo detail mismatch.',16,1);

 DECLARE @wh char(5),@sourcewh varchar(140),@ready bit,@tracked bit,@resource nvarchar(255);
 SELECT @sourcewh=original_wh FROM #src;
 EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@sourcewh,@LegacyWarehouse=@wh OUTPUT,@LegacyCustomer=@cust;
 IF @wh IS NULL BEGIN RAISERROR('Original invoice warehouse requires explicit routing.',16,1); RETURN; END;
 SET @tracked=0; SET @ready=0;
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@source AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si)
 AND (SELECT COUNT(*) FROM dbo.tSIHed WHERE cSINo=@si AND cCustCode=@cust AND cstatus='ACTIVE' AND cSItype='CH' AND cWHCode=@wh AND ISNULL(isFOB,0)=0)=1 SET @tracked=1;
 SELECT @sm=cSMCode FROM dbo.tSIHed WHERE cSINo=@si AND cCustCode=@cust;
 IF EXISTS(SELECT 1 FROM dbo.tEDISettings s WHERE s.IntegrationName='CreditMemo_QC_LIVE' AND s.Enabled=1 AND @dt>=s.CutoverDate AND s.SourceWarehouse=@sourcewh AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tSIHed h JOIN dbo.tDRHed d ON d.cDRNo=h.cDRNo WHERE h.cSINo=@si AND d.cSONo=s.PilotOrder))) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
 DECLARE @cmParty varchar(140),@cmRemaining decimal(22,2);
 SELECT @cmRemaining=-outstanding FROM #src;
 SET @r=N'SELECT customer FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' WHERE name='''+@CreditNote+'''';
 CREATE TABLE #cmParty(party varchar(140)); SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #cmParty EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #cmParty)<>1 BEGIN RAISERROR('Credit customer missing.',16,1); RETURN; END;
 SELECT @cmParty=party FROM #cmParty;
CREATE TABLE #p(typ varchar(140),doc varchar(140),party varchar(140),ptype varchar(140),acct nvarchar(140),amount decimal(28,9),target_company nvarchar(140),target_customer varchar(140),target_ds int,target_return int,target_si varchar(140),target_date datetime,target_gross decimal(28,9),target_outstanding decimal(28,9),target_acct nvarchar(140),target_currency varchar(10),ledger_id varchar(140),ledger_posting datetime,ledger_created datetime);
SET @r=N'SELECT p.against_voucher_type,p.against_voucher_no,p.party,p.party_type,p.account,p.amount,s.company,s.customer,s.docstatus,s.is_return,s.custom_invoice_number,s.posting_date,s.grand_total,s.outstanding_amount,s.debit_to,s.currency,p.name,p.posting_date,p.creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' p LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=p.against_voucher_no AND p.against_voucher_type=''Sales Invoice'' WHERE p.voucher_type=''Sales Invoice'' AND p.voucher_no='''+@CreditNote+''' AND p.delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #p EXEC sp_executesql @q;
-- ERPNext reconciliation creates a balanced Credit Note Journal Entry, not a replacement source PLE.
CREATE TABLE #recon(jv varchar(140),company nvarchar(140),ds int,vt varchar(140),typ varchar(140),doc varchar(140),party varchar(140),ptype varchar(140),acct nvarchar(140),amount decimal(28,9),target_company nvarchar(140),target_customer varchar(140),target_ds int,target_return int,target_si varchar(140),target_date datetime,target_gross decimal(28,9),target_outstanding decimal(28,9),target_acct nvarchar(140),target_currency varchar(10),ledger_id varchar(140),ledger_posting datetime,ledger_created datetime);
SET @r=N'SELECT p.voucher_no,j.company,j.docstatus,j.voucher_type,p.against_voucher_type,p.against_voucher_no,p.party,p.party_type,p.account,p.amount,s.company,s.customer,s.docstatus,s.is_return,s.custom_invoice_number,s.posting_date,s.grand_total,s.outstanding_amount,s.debit_to,s.currency,p.name,p.posting_date,p.creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' p JOIN '+@db+N'tabJournal Entry'+NCHAR(96)+N' j ON j.name=p.voucher_no LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=p.against_voucher_no AND p.against_voucher_type=''Sales Invoice'' WHERE p.voucher_type=''Journal Entry'' AND p.delinked=0 AND EXISTS(SELECT 1 FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' x WHERE x.voucher_type=''Journal Entry'' AND x.voucher_no=p.voucher_no AND x.against_voucher_type=''Sales Invoice'' AND x.against_voucher_no='''+@CreditNote+''' AND x.delinked=0)';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #recon EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #recon WHERE ds<>1 OR vt<>'Credit Note' OR company<>N'QC Styropackaging Corporation' OR ISNULL(typ,'')<>'Sales Invoice' OR ISNULL(party,'')<>@cmParty OR ISNULL(ptype,'')<>'Customer' OR ISNULL(acct,'')<>@ar OR amount IS NULL OR amount=0 OR amount<>ROUND(amount,2) OR (doc=@CreditNote AND amount<=0) OR (doc<>@CreditNote AND (amount>=0 OR ISNULL(target_return,1)<>0))) OR EXISTS(SELECT jv FROM #recon GROUP BY jv HAVING SUM(amount)<>0 OR COUNT(DISTINCT CASE WHEN amount>0 THEN doc END)<>1 OR SUM(CASE WHEN doc=@CreditNote THEN amount ELSE 0 END)<=0) BEGIN RAISERROR('Unbalanced or ambiguous reconciliation Journal Entry.',16,1); RETURN; END;
-- Preserve original negative credit ledger; apply the positive self offset and negative target allocations.
INSERT #p(typ,doc,party,ptype,acct,amount,target_company,target_customer,target_ds,target_return,target_si,target_date,target_gross,target_outstanding,target_acct,target_currency,ledger_id,ledger_posting,ledger_created)
SELECT typ,doc,party,ptype,acct,amount,target_company,target_customer,target_ds,target_return,target_si,target_date,target_gross,target_outstanding,target_acct,target_currency,ledger_id,ledger_posting,ledger_created FROM #recon;

IF NOT EXISTS(SELECT 1 FROM #p) OR EXISTS(SELECT 1 FROM #p WHERE typ<>'Sales Invoice' OR party<>@cmParty OR ptype<>'Customer' OR acct<>@ar OR amount IS NULL OR amount=0 OR (doc<>@CreditNote AND amount>=0) OR amount<>ROUND(amount,2) OR target_company IS NULL OR target_company<>N'QC Styropackaging Corporation' OR target_customer<>@cmParty OR target_ds<>1 OR target_acct<>@ar OR target_currency<>'PHP' OR (doc<>@CreditNote AND (target_return<>0 OR ISNULL(LEN(target_si),0) NOT BETWEEN 1 AND 10 OR target_gross<=0 OR target_outstanding<0 OR target_outstanding>target_gross))) OR (SELECT SUM(amount) FROM #p)<>-@amt OR ISNULL((SELECT SUM(amount) FROM #p WHERE doc=@CreditNote),0)<>-@cmRemaining BEGIN RAISERROR('Unsupported or inconsistent active PLE application evidence.',16,1); RETURN; END;
IF EXISTS(SELECT doc FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_gross HAVING -SUM(amount)>target_gross) BEGIN RAISERROR('Credit exceeds target invoice.',16,1); RETURN; END;

SELECT doc TargetInvoice,target_si LegacySI,target_date InvoiceDate,target_gross InvoiceGross,target_outstanding CurrentERPOutstanding,-SUM(amount) DesiredAppliedAmount,MIN(ledger_created) FirstPLECreated,MAX(ledger_created) LastPLECreated,MIN(ledger_posting) FirstPLEPostingDate,MAX(ledger_posting) LastPLEPostingDate,COUNT(*) SourceLedgerRows
INTO #applications FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_si,target_date,target_gross,target_outstanding;


 IF EXISTS(SELECT LegacySI FROM #applications GROUP BY LegacySI HAVING COUNT(*)>1) BEGIN RAISERROR('Ambiguous application target.',16,1); RETURN; END;

 IF @Post=0 BEGIN SELECT 'PREVIEW' EDIAction,@CreditNote SourceCredit,@si OriginalSI,@amt CreditAmount,@wh Warehouse,@tracked TrackedOriginalSI,@ready PostingEnabled; SELECT * FROM #detail; SELECT * FROM #applications; RETURN; END;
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
 INSERT #num EXEC dbo.sp_EDI_EG_ReserveReceivableNumber @SourceCompany=N'QC Styropackaging Corporation',@SourceDocType='LIVE:Sales Invoice',@SourceDocumentNo=@CreditNote,@LegacyDocType='CM',@Reserve=1;
 SELECT @cm=LegacyDocumentNo FROM #num;
 IF @cm IS NULL OR EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@cm AND (SourceCompany<>N'QC Styropackaging Corporation' OR SourceDocType<>'LIVE:Sales Invoice' OR SourceDocumentNo<>@CreditNote OR SourceDetailKey<>'' OR LegacyDocType<>'CM')) RAISERROR('Credit memo ownership mismatch.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@cm)
BEGIN
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='CreditMemo_QC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND SyncedSnapshot=@cm+'|'+@si) OR (SELECT COUNT(*) FROM dbo.tDMCMHed WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@cm AND cMemoType='CM' AND cCustCode=@cust AND cSMCode=@sm AND ISNULL(nPDCamt,0)=0 AND cstatus='ACTIVE' AND dMemoDate=@dt AND cuserid='EDI')<>1 OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='CM' AND cDocNo=@cm) RAISERROR('Memo identity or applications require review.',16,1);
DECLARE @oldDetail nvarchar(max),@newDetail nvarchar(max),@priorDetail nvarchar(max),@dAcct char(10),@dDesc char(50),@dAmt decimal(22,2),@dAction varchar(10);
SELECT @oldDetail=CONVERT(nvarchar(max),(SELECT RTRIM(cAcctCode) acct,RTRIM(cAcctName) descr,nAmt amt FROM dbo.tDMCMDet WHERE cMemoNo=@cm ORDER BY cAcctCode FOR XML RAW('line'),ROOT('details'),TYPE));
SELECT @priorDetail=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='MemoDetails_QC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced';
IF @priorDetail IS NULL OR @priorDetail<>@oldDetail RAISERROR('Prior memo detail snapshot missing or legacy drift.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@cm) OR EXISTS(SELECT 1 FROM #applications)
BEGIN
IF (SELECT COUNT(*) FROM dbo.tDMCMDet WHERE cMemoNo=@cm)<>(SELECT COUNT(*) FROM #detail) OR EXISTS(SELECT 1 FROM #detail x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDMCMDet d WHERE d.cMemoNo=@cm AND d.cAcctCode=x.acct AND d.nAmt=x.amt AND RTRIM(d.cAcctName)=RTRIM(x.descr))) OR NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@cm AND nTotalAmt=@amt) RAISERROR('Applied memo detail change requires unapplication first.',16,1);
COMMIT; DECLARE @syncResult int; EXEC @syncResult=dbo.sp_EDI_EG_SyncCreditApplications_Live @CreditNote=@CreditNote,@Post=1; RETURN @syncResult;
END;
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
DECLARE @appSI varchar(10),@appDate datetime,@appAmt decimal(22,2),@appAt datetime,@appBalance decimal(22,2),@appSnapshot nvarchar(max);
IF EXISTS(SELECT 1 FROM #applications) AND NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='CreditApplications_QC_LIVE' AND Enabled=1 AND CutoverDate<=@dt AND PilotOrder IS NULL) RAISERROR('Credit application posting disabled.',16,1);
IF EXISTS(SELECT 1 FROM #applications a WHERE (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cSINo=a.LegacySI COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cSItype='CH' AND h.dSIDate=a.InvoiceDate AND h.nSIAmt=a.InvoiceGross AND ISNULL(h.isFOB,0)=0)<>1) RAISERROR('Initial application target mismatch.',16,1);
DECLARE initialApps CURSOR LOCAL FAST_FORWARD FOR SELECT LegacySI,InvoiceDate,DesiredAppliedAmount,LastPLECreated FROM #applications ORDER BY LegacySI;
OPEN initialApps; FETCH NEXT FROM initialApps INTO @appSI,@appDate,@appAmt,@appAt;
WHILE @@FETCH_STATUS=0 BEGIN
SET @appBalance=NULL;
SELECT @appBalance=nSIAmt-nPaidAmt-nPDCamt-nEVAT FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@appSI AND cCustCode=@cust AND cstatus='ACTIVE';
IF @appBalance IS NULL OR @appBalance<@appAmt OR @appAt IS NULL RAISERROR('Initial credit application balance invalid.',16,1);
INSERT dbo.tDMCMDet2(cMemoNo,cDocType,cDocNo,cDocDate,nDocAmt,nAppliedAmt,dApplied) VALUES(@cm,'SI',@appSI,@appDate,@appBalance,@appAmt,@appAt);
IF @@ROWCOUNT<>1 RAISERROR('Initial credit application row mismatch.',16,1);
FETCH NEXT FROM initialApps INTO @appSI,@appDate,@appAmt,@appAt;
END; CLOSE initialApps; DEALLOCATE initialApps;
IF NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@cm AND nAmtPaid=@amt-@cmRemaining AND nPDCamt=0) OR (SELECT COUNT(*) FROM dbo.tDMCMDet2 WHERE cMemoNo=@cm)<>(SELECT COUNT(*) FROM #applications) RAISERROR('Initial credit application result mismatch.',16,1);
SELECT @appSnapshot=CONVERT(nvarchar(max),(SELECT CONVERT(varchar(10),RTRIM(cDocNo)) si,cDocDate dt,CONVERT(decimal(22,2),nDocAmt) balance,CONVERT(decimal(22,2),nAppliedAmt) amt,dApplied applied FROM dbo.tDMCMDet2 WHERE cMemoNo=@cm AND cDocType='SI' ORDER BY cDocNo FOR XML RAW('app'),ROOT('applications'),TYPE));
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('CreditApplications_QC_LIVE',@CreditNote,@appSnapshot,'INSERT','Synced',GETDATE(),GETDATE(),0);
COMMIT; SELECT 'INSERT' EDIAction,@cm LegacyCM; RETURN 10;
 END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END