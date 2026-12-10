CREATE PROCEDURE dbo.sp_EDI_SyncORApplications @PaymentEntry varchar(140), @Post bit=0 AS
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
IF @maps<>1 BEGIN SELECT CASE WHEN @maps=0 THEN 'NEW_OR_MAPPING_REQUIRED' ELSE 'AMBIGUOUS_OR_MAPPING' END EDIAction,@orno LegacyOR; SELECT * FROM #wanted ORDER BY doc; RETURN; END;
IF (SELECT COUNT(*) FROM dbo.tORHed WHERE cORNo=@orno AND cstatus='ACTIVE')<>1 OR (SELECT COUNT(*) FROM dbo.tORDet WHERE cORNo=@orno)<>1 BEGIN SELECT 'HEADER_OR_INSTRUMENT_REVIEW' EDIAction; RETURN; END;
SELECT @instrument=cCheckNo FROM dbo.tORDet WHERE cORNo=@orno;
IF EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@orno AND (cCheckNo<>@instrument OR cDocType<>'SI' OR ISNULL(nevat,0)<>0)) BEGIN SELECT 'SPECIAL_APPLICATION_REVIEW' EDIAction; RETURN; END;
SELECT RTRIM(cDocNo) legacy,nAmtApplied amt INTO #actual FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType='SI';
SELECT @orno LegacyOR,@instrument Instrument,COALESCE(w.legacy,a.legacy) LegacySI,w.doc SourceInvoice,a.amt ExistingAmount,w.amt DesiredAmount,CASE WHEN a.legacy IS NULL THEN 'INSERT_CANDIDATE' WHEN w.legacy IS NULL THEN 'UNAPPLY_CANDIDATE' WHEN a.amt<>w.amt THEN 'UPDATE_CANDIDATE' ELSE 'SKIP_CANDIDATE' END ProposedAction FROM #wanted w FULL OUTER JOIN #actual a ON w.legacy COLLATE DATABASE_DEFAULT=a.legacy COLLATE DATABASE_DEFAULT ORDER BY LegacySI;
IF @Post=0 BEGIN SELECT 'PREVIEW_ONLY' EDIAction,0 Posted; RETURN; END;
DECLARE @ns varchar(50),@prior nvarchar(max),@actualSnapshot nvarchar(max),@next nvarchar(max),@lock int,@err nvarchar(2048),@cust varchar(5),@sm varchar(2),@wh varchar(5),@dt datetime,@paid decimal(22,2),@doc varchar(10),@amt decimal(22,2),@old decimal(22,2),@sidate datetime,@applied datetime,@balance decimal(22,2),@resource nvarchar(255);
SET @ns='ORApplications_QC_LIVE';
IF LOWER(SYSTEM_USER) IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') BEGIN RAISERROR('Exempt execution identity.',16,1); RETURN; END;
BEGIN TRY
BEGIN TRAN;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Receipt lock unavailable.',16,1);
IF (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap WITH(UPDLOCK,HOLDLOCK) WHERE LegacyDocType='OR' AND LegacyDocumentNo=@orno)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocType='OR' AND LegacyDocumentNo=@orno AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@PaymentEntry AND SourceDetailKey='') RAISERROR('Receipt ownership mismatch.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName IN ('PaymentEntry_QC_LIVE','PaymentEntryCheque_QC_LIVE') AND DocumentNo=@PaymentEntry AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND SyncedSnapshot=@orno) RAISERROR('Original receipt trace required.',16,1);
SELECT @cust=cCustCode,@sm=cSMCode,@wh=cWhouse,@dt=dORDate FROM dbo.tORHed WITH(UPDLOCK,HOLDLOCK) WHERE cORNo=@orno AND cstatus='ACTIVE' AND ISNULL(nevat,0)=0;
IF @cust IS NULL OR NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@ns AND Enabled=1 AND LegacyWarehouse=@wh AND CutoverDate<=@dt AND PilotOrder IS NULL) RAISERROR('Application posting not enabled.',16,1);
SELECT @paid=paid FROM #h;
IF (SELECT COUNT(*) FROM dbo.tORDet WITH(UPDLOCK,HOLDLOCK) WHERE cORNo=@orno)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@orno AND cCheckNo=@instrument AND cType IN ('C','D','G') AND nAmt=@paid) RAISERROR('Instrument mismatch.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORDet2 WITH(UPDLOCK,HOLDLOCK) WHERE cORNo=@orno AND (cCheckNo<>@instrument OR cDocType<>'SI' OR ISNULL(nevat,0)<>0 OR ISNULL(nfob,0)<>0 OR ccustcode<>@cust)) RAISERROR('Special application unsupported.',16,1);
SELECT @actualSnapshot=CONVERT(nvarchar(max),(SELECT RTRIM(cDocNo) doc,nAmtApplied amt,dDocDate docdate,nDocBalance balance,nnetamt net,dApplied applied,cAppBy appby,ccustcode cust,csmcode sm FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument ORDER BY cDocNo FOR XML RAW('app'),ROOT('applications'),TYPE));
SELECT @prior=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@ns AND DocumentNo=@PaymentEntry AND Status='Synced';
IF @prior IS NULL OR @prior<>@actualSnapshot RAISERROR('Prior application snapshot missing or legacy drift detected.',16,1);
IF EXISTS(SELECT 1 FROM #wanted w WHERE w.cust IS NULL OR w.cust<>@cust OR (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cSINo=w.legacy COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cSItype='CH' AND h.cWHCode=@wh AND h.dSIDate=w.sidate AND h.nSIAmt=w.gross AND ISNULL(h.isFOB,0)=0)<>1) RAISERROR('Target invoice identity mismatch.',16,1);
IF EXISTS(SELECT 1 FROM #actual a WHERE NOT EXISTS(SELECT 1 FROM dbo.tORDet2 d WHERE d.cORNo=@orno AND d.cCheckNo=@instrument AND d.cDocType='SI' AND d.cDocNo=a.legacy COLLATE DATABASE_DEFAULT AND d.nAmtApplied=a.amt)) OR (SELECT COUNT(*) FROM #actual)<>(SELECT COUNT(*) FROM dbo.tORDet2 WHERE cORNo=@orno) RAISERROR('Application changed during preview.',16,1);
DECLARE changes CURSOR LOCAL FAST_FORWARD FOR SELECT COALESCE(w.legacy,a.legacy),w.amt,a.amt,w.sidate,(SELECT MAX(p.created) FROM #ple p WHERE p.typ='Sales Invoice' AND p.doc=w.doc) FROM #wanted w FULL OUTER JOIN #actual a ON w.legacy COLLATE DATABASE_DEFAULT=a.legacy COLLATE DATABASE_DEFAULT WHERE w.amt IS NULL OR a.amt IS NULL OR w.amt<>a.amt ORDER BY CASE WHEN w.amt IS NULL THEN 0 WHEN w.amt<a.amt THEN 1 ELSE 2 END,COALESCE(w.legacy,a.legacy);
OPEN changes; FETCH NEXT FROM changes INTO @doc,@amt,@old,@sidate,@applied;
WHILE @@FETCH_STATUS=0
BEGIN
SET @resource='EDI_LIVE_SI_'+UPPER(@doc);
EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Invoice lock unavailable.',16,1);
IF @amt IS NULL
 DELETE dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType='SI' AND cDocNo=@doc AND nAmtApplied=@old;
ELSE IF @old IS NOT NULL
 UPDATE dbo.tORDet2 SET nAmtApplied=@amt,nnetamt=@amt WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType='SI' AND cDocNo=@doc AND nAmtApplied=@old;
ELSE
BEGIN
SET @balance=NULL;
SELECT @balance=nSIAmt-nPaidAmt-nPDCamt-nEVAT FROM dbo.tSIHed WHERE cSINo=@doc AND cCustCode=@cust AND cstatus='ACTIVE';
IF @balance IS NULL OR @balance<@amt OR @applied IS NULL RAISERROR('Native available balance or application evidence invalid.',16,1);
INSERT dbo.tORDet2(cORNo,cCheckNo,cDocType,cDocNo,dDocDate,nDocBalance,nAmtApplied,nevat,nnetamt,ccustcode,csmcode,nfob,dApplied,cAppBy) VALUES(@orno,@instrument,'SI',@doc,@sidate,@balance,@amt,0,@amt,@cust,@sm,0,@applied,'EDI');
END;
IF @@ROWCOUNT<>1 RAISERROR('Application operation row count mismatch.',16,1);
FETCH NEXT FROM changes INTO @doc,@amt,@old,@sidate,@applied;
END;
CLOSE changes; DEALLOCATE changes;
IF (SELECT COUNT(*) FROM dbo.tORDet2 WHERE cORNo=@orno)<>(SELECT COUNT(*) FROM #wanted) OR EXISTS(SELECT 1 FROM #wanted w WHERE NOT EXISTS(SELECT 1 FROM dbo.tORDet2 d WHERE d.cORNo=@orno AND d.cCheckNo=@instrument AND d.cDocType='SI' AND d.cDocNo=w.legacy COLLATE DATABASE_DEFAULT AND d.nAmtApplied=w.amt)) RAISERROR('Application result mismatch.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@orno AND cCheckNo=@instrument AND nAppliedAmt=ISNULL((SELECT SUM(amt) FROM #wanted),0)) RAISERROR('Native instrument total mismatch.',16,1);
SELECT @next=CONVERT(nvarchar(max),(SELECT RTRIM(cDocNo) doc,nAmtApplied amt,dDocDate docdate,nDocBalance balance,nnetamt net,dApplied applied,cAppBy appby,ccustcode cust,csmcode sm FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument ORDER BY cDocNo FOR XML RAW('app'),ROOT('applications'),TYPE));
UPDATE dbo.tEDITransaction SET SyncedSnapshot=@next,LastAction=CASE WHEN @next=@prior THEN 'SKIP' ELSE 'UPDATE' END,LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName=@ns AND DocumentNo=@PaymentEntry;
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@ns,@PaymentEntry,CASE WHEN @next=@prior THEN 'SKIP' ELSE 'UPDATE' END,'Synced',GETDATE(),'Native application delta');
COMMIT;
SELECT CASE WHEN @next=@prior THEN 'SKIP' ELSE 'UPDATE' END EDIAction; RETURN 10;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END