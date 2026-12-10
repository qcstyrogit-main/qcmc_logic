CREATE PROCEDURE dbo.sp_EDI_CreateReceipt_Live @PaymentEntry varchar(140), @Post bit=0, @CollectionWarehouse varchar(140)=NULL AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF @Post IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid execution context.',16,1); RETURN; END;
IF DB_NAME()<>'ARIS' OR @PaymentEntry IS NULL OR @PaymentEntry NOT LIKE 'ACC-REC-%' OR @PaymentEntry LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid receipt identity.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@orno varchar(10),@instrument varchar(15),@maps int;
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
CREATE TABLE #h(company varchar(140),party varchar(140),ds int,ptype varchar(30),paid decimal(28,9),allocated decimal(28,9),unallocated decimal(28,9),intercompany int);
SET @r=N'SELECT company,party,docstatus,payment_type,paid_amount,total_allocated_amount,unallocated_amount,IF(IFNULL(custom_intercompany_source_payment_entry,'''')<>'''' OR IFNULL(custom_intercompany_target_payment_entry,'''')<>'''',1,0) FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' WHERE name='''+@PaymentEntry+''' AND party_type=''Customer''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #h EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)<>1 OR EXISTS(SELECT 1 FROM #h WHERE company<>'QC Styropackaging Corporation' OR ds<>1 OR ptype<>'Receive' OR intercompany<>0) BEGIN RAISERROR('Submitted non-intercompany receipt required.',16,1); RETURN; END;
SELECT @maps=COUNT(*),@orno=MAX(LegacyDocumentNo) FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany='QC Styropackaging Corporation' AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@PaymentEntry AND SourceDetailKey='' AND LegacyDocType='OR';
CREATE TABLE #ref(line varchar(140),typ varchar(140),doc varchar(140),amt decimal(28,9),legacy varchar(140),company varchar(140),party varchar(140),ds int,ret int, sidate datetime, gross decimal(28,9), cust varchar(140));
SET @r=N'SELECT r.name,r.reference_doctype,r.reference_name,r.allocated_amount,s.custom_invoice_number,s.company,s.customer,s.docstatus,s.is_return,s.posting_date,s.grand_total,c.custom_legacy_qc_code FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' LEFT JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE r.parent='''+@PaymentEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ref EXEC sp_executesql @q;
CREATE TABLE #ple(typ varchar(140),doc varchar(140),amt decimal(28,9),created datetime);
SET @r=N'SELECT against_voucher_type,against_voucher_no,amount,creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Payment Entry'' AND voucher_no='''+@PaymentEntry+''' AND delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #ref r CROSS JOIN #h h WHERE r.typ<>'Sales Invoice' OR ISNULL(r.ret,1)<>0 OR ISNULL(r.ds,0)<>1 OR ISNULL(r.company,'')<>h.company OR ISNULL(r.party,'')<>h.party OR ISNULL(LEN(r.legacy),0) NOT BETWEEN 1 AND 10 OR r.amt IS NULL OR r.amt<=0 OR r.amt<>ROUND(r.amt,2)) BEGIN SELECT 'SOURCE_REFERENCE_REVIEW' EDIAction; RETURN; END;
SELECT doc,MIN(legacy) legacy,SUM(amt) amt,MIN(sidate) sidate,MIN(gross) gross,MIN(cust) cust INTO #wanted FROM #ref GROUP BY doc;
IF EXISTS(SELECT legacy FROM #wanted GROUP BY legacy HAVING COUNT(*)>1) OR EXISTS(SELECT 1 FROM #wanted w WHERE w.amt<>-ISNULL((SELECT SUM(p.amt) FROM #ple p WHERE p.typ='Sales Invoice' AND p.doc=w.doc),0)) OR EXISTS(SELECT 1 FROM #ple p WHERE NOT EXISTS(SELECT 1 FROM #wanted w WHERE p.typ='Sales Invoice' AND p.doc=w.doc) AND NOT(p.typ='Payment Entry' AND p.doc=@PaymentEntry)) OR EXISTS(SELECT 1 FROM #h h WHERE h.paid<>h.allocated+h.unallocated OR h.allocated<>ISNULL((SELECT SUM(amt) FROM #wanted),0) OR h.unallocated<0 OR h.unallocated<>-ISNULL((SELECT SUM(amt) FROM #ple WHERE typ='Payment Entry' AND doc=@PaymentEntry),0)) BEGIN SELECT 'LEDGER_REVIEW' EDIAction; RETURN; END;

-- Fetch header independently of invoice references.
CREATE TABLE #receipt(cust varchar(140),mode varchar(140),account varchar(140),dt datetime,created datetime,checkno varchar(140),checkdate datetime,bank varchar(140),partybank varchar(140),bankparty varchar(140),banktype varchar(140),party varchar(140),deds int,taxes int,received decimal(28,9));
SET @r=N'SELECT c.custom_legacy_qc_code,p.mode_of_payment,p.paid_to,p.posting_date,p.creation,p.reference_no,p.reference_date,b.bank,p.party_bank_account,b.party,b.party_type,p.party,(SELECT COUNT(*) FROM '+@db+N'tabPayment Entry Deduction'+NCHAR(96)+N' d WHERE d.parent=p.name),(SELECT COUNT(*) FROM '+@db+N'tabAdvance Taxes and Charges'+NCHAR(96)+N' t WHERE t.parent=p.name),p.received_amount FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' p JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=p.party LEFT JOIN '+@db+N'tabBank Account'+NCHAR(96)+N' b ON b.name=p.party_bank_account WHERE p.name='''+@PaymentEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #receipt EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #receipt)<>1 OR EXISTS(SELECT 1 FROM #receipt r CROSS JOIN #h h WHERE ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR r.received<>h.paid OR h.paid<=0 OR h.paid<>ROUND(h.paid,2) OR r.dt IS NULL OR r.dt>GETDATE() OR r.mode NOT IN ('Cash','Cheque') OR r.deds<>0 OR r.taxes<>0) BEGIN SELECT 'RECEIPT_OR_SPECIAL_DEDUCTION_REVIEW' EDIAction; RETURN; END;
DECLARE @co nvarchar(140),@cust varchar(5),@mode varchar(140),@account varchar(140),@dt datetime,@created datetime,@paid decimal(22,2),@allocated decimal(22,2),@bank varchar(10),@type char(1),@checkdate datetime,@clear datetime,@wh varchar(5),@sourcewh varchar(140),@sm varchar(2),@integration varchar(50),@ns varchar(50),@ready bit,@modeReady bit,@lock int,@err nvarchar(2048),@doc varchar(10),@amt decimal(22,2),@sidate datetime,@applied datetime,@balance decimal(22,2),@snapshot nvarchar(max);
SELECT @co=company,@paid=paid,@allocated=allocated FROM #h;
SELECT @cust=cust,@mode=mode,@account=account,@dt=dt,@created=created FROM #receipt;
SET @integration=CASE @mode WHEN 'Cash' THEN 'PaymentEntry_QC_LIVE' ELSE 'PaymentEntryCheque_QC_LIVE' END;
SET @ns='ORApplications_QC_LIVE'; SET @ready=0; SET @modeReady=0;
IF (SELECT COUNT(*) FROM dbo.MCustomer WHERE cCustCode=@cust)<>1 BEGIN RAISERROR('Customer mapping invalid.',16,1); RETURN; END;
SELECT @sm=cSMcode FROM dbo.MCustomer WHERE cCustCode=@cust;
IF NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMcode=@sm) BEGIN RAISERROR('Salesman mapping missing.',16,1); RETURN; END;
-- Determine the invoice source warehouse without requiring an existing legacy invoice.
CREATE TABLE #routes(doc varchar(140),wh varchar(140));
SET @r=N'SELECT DISTINCT s.name,s.set_warehouse FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent='''+@PaymentEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #routes EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #routes WHERE ISNULL(wh,'')='') OR (SELECT COUNT(DISTINCT wh) FROM #routes)>1 BEGIN SELECT 'MIXED_OR_MISSING_WAREHOUSE_REVIEW' EDIAction; RETURN; END;
SELECT @sourcewh=MIN(wh) FROM #routes;
IF @sourcewh IS NULL SET @sourcewh=@CollectionWarehouse;
IF @CollectionWarehouse IS NOT NULL AND @sourcewh<>@CollectionWarehouse BEGIN SELECT 'WAREHOUSE_CONFLICT' EDIAction; RETURN; END;
EXEC dbo.sp_EDI_ResolveFGWarehouse @SourceWarehouse=@sourcewh,@LegacyWarehouse=@wh OUTPUT,@LegacyCustomer=@cust;
IF @mode='Cash' BEGIN
SELECT @instrument=LegacyInstrument,@bank=LegacyBankCode FROM dbo.tEDIReceivableModeMap WHERE SourceMode='Cash' AND Treatment='CASH' AND Enabled=1;
SET @type='C'; SET @checkdate=@dt;
IF @instrument IS NOT NULL AND @bank IS NOT NULL AND EXISTS(SELECT 1 FROM dbo.tEDIReceivableAccountMap a JOIN dbo.mCOA c ON c.cAcctCode=a.LegacyAccount WHERE a.SourceAccount=@account COLLATE DATABASE_DEFAULT AND a.Enabled=1 AND a.Treatment='CASH') SET @modeReady=1;
END ELSE BEGIN
IF EXISTS(SELECT 1 FROM #receipt WHERE ISNULL(LEN(LTRIM(RTRIM(checkno))),0) NOT BETWEEN 1 AND 15 OR checkdate IS NULL OR (ISNULL(partybank,'')<>'' AND (ISNULL(bankparty,'')<>party OR ISNULL(banktype,'')<>'Customer'))) BEGIN RAISERROR('Invalid cheque instrument.',16,1); RETURN; END;
SELECT @instrument=checkno,@checkdate=checkdate,@bank=CASE WHEN ISNULL(partybank,'')='' THEN '' ELSE (SELECT MAX(LegacyBankCode) FROM dbo.tEDIReceivableBankMap WHERE SourceBank=r.bank COLLATE DATABASE_DEFAULT AND Enabled=1) END FROM #receipt r;
SET @type=CASE WHEN @checkdate<=@dt THEN 'C' WHEN @checkdate>GETDATE() THEN 'D' ELSE 'G' END;
SET @clear=CASE WHEN @type='C' THEN @dt ELSE NULL END;
IF @bank IS NOT NULL AND @type IN ('C','D') AND EXISTS(SELECT 1 FROM dbo.tEDIReceivableModeMap WHERE SourceMode='Cheque' AND Treatment='CHEQUE' AND Enabled=1) AND EXISTS(SELECT 1 FROM dbo.tEDIReceivableAccountMap a JOIN dbo.mCOA c ON c.cAcctCode=a.LegacyAccount WHERE a.SourceAccount=@account COLLATE DATABASE_DEFAULT AND a.Enabled=1 AND a.Treatment IN ('CHEQUE','PDC')) SET @modeReady=1;
END;
IF @wh IS NOT NULL AND EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName=@integration AND Enabled=1 AND SourceWarehouse=@sourcewh AND LegacyWarehouse=@wh AND CutoverDate<=@dt AND PilotOrder IS NULL) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
IF @Post=0 BEGIN
SELECT CASE WHEN @maps=1 THEN 'EXISTING_OR_APPLICATION_SYNC' WHEN @maps>1 THEN 'AMBIGUOUS_MAPPING' WHEN @wh IS NULL THEN 'WAREHOUSE_REVIEW' ELSE 'CREATE_PREVIEW' END EDIAction,@PaymentEntry SourcePayment,@mode Mode,@cust Customer,@sm Salesman,@wh Warehouse,@instrument Instrument,@bank BankCode,@type Classification,@paid ReceiptAmount,@allocated AppliedAmount,@paid-@allocated UnallocatedAmount,@modeReady ModeAndAccountReady,@ready PostingEnabled,@orno ExistingOR;
SELECT * FROM #wanted ORDER BY doc; RETURN; END;
IF @maps=1 BEGIN DECLARE @appResult int; EXEC @appResult=dbo.sp_EDI_SyncORApplications @PaymentEntry=@PaymentEntry,@Post=1; RETURN @appResult; END;
IF @maps<>0 OR @ready<>1 OR @modeReady<>1 BEGIN RAISERROR('Receipt mapping or posting not approved.',16,1); RETURN; END;
BEGIN TRY
BEGIN TRAN;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Receipt lock unavailable.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND Enabled=1 AND SourceWarehouse=@sourcewh AND LegacyWarehouse=@wh AND CutoverDate<=@dt AND PilotOrder IS NULL) RAISERROR('Posting disabled.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WITH(UPDLOCK,HOLDLOCK) WHERE SourceCompany=@co AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@PaymentEntry) OR EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName IN (@integration,@ns) AND DocumentNo=@PaymentEntry) RAISERROR('Existing receipt mapping or trace.',16,1);
IF EXISTS(SELECT 1 FROM #wanted w WHERE w.cust IS NULL OR w.cust<>@cust OR (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cSINo=w.legacy COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cSItype='CH' AND h.cWHCode=@wh AND h.dSIDate=w.sidate AND h.nSIAmt=w.gross AND ISNULL(h.isFOB,0)=0)<>1) RAISERROR('Target invoice identity mismatch.',16,1);
CREATE TABLE #num(LegacyDocumentNo varchar(10),EDIAction varchar(20));
INSERT #num EXEC dbo.sp_EDI_ReserveReceivableNumber @SourceCompany=@co,@SourceDocType='LIVE:Payment Entry',@SourceDocumentNo=@PaymentEntry,@LegacyDocType='OR',@Reserve=1;
SELECT @orno=LegacyDocumentNo FROM #num;
IF @orno IS NULL OR EXISTS(SELECT 1 FROM dbo.tORHed WHERE cORNo=@orno) OR EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@orno) OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@orno) OR EXISTS(SELECT 1 FROM dbo.tORHed_EDI WHERE cORNo=@orno) RAISERROR('Receipt collision.',16,1);
INSERT dbo.tORHed(cORNo,dORDate,cCustCode,cSMCode,cWhouse,cuserid,dentry,cstatus,nevat,cremarks) VALUES(@orno,@dt,@cust,@sm,@wh,'EDI',@created,'ACTIVE',0,'ERPNext EDI receipt');
INSERT dbo.tORDet(cORNo,cCheckNo,cBankCode,dCheckDate,nAmt,nAppliedAmt,cType,dDateCleared,cadvance) VALUES(@orno,@instrument,@bank,@checkdate,@paid,0,@type,@clear,'');
DECLARE apps CURSOR LOCAL FAST_FORWARD FOR SELECT w.legacy,w.amt,w.sidate,(SELECT MAX(p.created) FROM #ple p WHERE p.typ='Sales Invoice' AND p.doc=w.doc) FROM #wanted w ORDER BY w.legacy;
OPEN apps; FETCH NEXT FROM apps INTO @doc,@amt,@sidate,@applied;
WHILE @@FETCH_STATUS=0 BEGIN
SET @balance=NULL;
SELECT @balance=nSIAmt-nPaidAmt-nPDCamt-nEVAT FROM dbo.tSIHed WHERE cSINo=@doc AND cCustCode=@cust AND cstatus='ACTIVE';
IF @balance IS NULL OR @balance<@amt OR @applied IS NULL RAISERROR('Invoice available balance or application evidence invalid.',16,1);
INSERT dbo.tORDet2(cORNo,cCheckNo,cDocType,cDocNo,dDocDate,nDocBalance,nAmtApplied,nevat,nnetamt,ccustcode,csmcode,nfob,dApplied,cAppBy) VALUES(@orno,@instrument,'SI',@doc,@sidate,@balance,@amt,0,@amt,@cust,@sm,0,@applied,'EDI');
FETCH NEXT FROM apps INTO @doc,@amt,@sidate,@applied;
END;
CLOSE apps; DEALLOCATE apps;
IF NOT EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@orno AND cCheckNo=@instrument AND nAmt=@paid AND nAppliedAmt=@allocated) OR (SELECT COUNT(*) FROM dbo.tORDet2 WHERE cORNo=@orno)<>(SELECT COUNT(*) FROM #wanted) RAISERROR('Native receipt result mismatch.',16,1);
SELECT @snapshot=CONVERT(nvarchar(max),(SELECT RTRIM(cDocNo) doc,nAmtApplied amt,dDocDate docdate,nDocBalance balance,nnetamt net,dApplied applied,cAppBy appby,ccustcode cust,csmcode sm FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument ORDER BY cDocNo FOR XML RAW('app'),ROOT('applications'),TYPE));
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES(@integration,@PaymentEntry,@orno,'INSERT','Synced',GETDATE(),GETDATE(),0);
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES(@ns,@PaymentEntry,@snapshot,'INSERT','Synced',GETDATE(),GETDATE(),0);
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@integration,@PaymentEntry,'INSERT','Synced',GETDATE(),'General receipt native transfer');
COMMIT; SELECT 'INSERT' EDIAction,@orno LegacyOR; RETURN 10;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END