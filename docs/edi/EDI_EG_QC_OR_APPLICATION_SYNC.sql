ALTER PROCEDURE dbo.sp_EDI_EG_SyncORApplications
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @PaymentEntry varchar(140), @Post bit=0 AS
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
-- Independently submitted Journal Entry debit memo references; never generate a DM from an OR.
CREATE TABLE #dmref(line varchar(140),company varchar(140),party varchar(140),ds int,dt datetime,gross decimal(28,9),cust varchar(140));
IF EXISTS(SELECT 1 FROM #ref WHERE typ='Journal Entry') BEGIN
SET @r=N'SELECT r.name,j.company,a.party,j.docstatus,j.posting_date,a.debit,c.custom_legacy_qc_code FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabJournal Entry'+NCHAR(96)+N' j ON j.name=r.reference_name JOIN '+@db+N'tabJournal Entry Account'+NCHAR(96)+N' a ON a.parent=j.name JOIN '+@db+N'tabAccount'+NCHAR(96)+N' k ON k.name=a.account JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=a.party JOIN '+@db+N'tabPayment Entry'+NCHAR(96)+N' pe ON pe.name=r.parent AND pe.paid_from=a.account AND pe.party=a.party WHERE r.reference_doctype=''Journal Entry'' AND r.parent='''+@PaymentEntry+''' AND a.party_type=''Customer'' AND k.account_type=''Receivable'' AND a.debit>0 AND a.credit=0 AND a.debit=j.total_debit AND j.total_debit=j.total_credit';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #dmref EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #ref r WHERE r.typ='Journal Entry' AND (SELECT COUNT(*) FROM #dmref j WHERE j.line=r.line)<>1) BEGIN SELECT 'DM_SOURCE_REVIEW' EDIAction; RETURN; END;
IF EXISTS(SELECT 1 FROM #ref r CROSS JOIN #h h WHERE r.typ='Journal Entry' AND (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap m JOIN dbo.tEDITransaction t ON t.IntegrationName='DebitMemo_QC_LIVE' AND t.DocumentNo=m.SourceDocumentNo AND t.Status='Synced' AND t.LastAction IN ('INSERT','UPDATE','SKIP') AND t.SyncedSnapshot=m.LegacyDocumentNo WHERE m.SourceCompany=h.company COLLATE DATABASE_DEFAULT AND m.SourceDocType='LIVE:Journal Entry' AND m.SourceDocumentNo=r.doc COLLATE DATABASE_DEFAULT AND m.SourceDetailKey='' AND m.LegacyDocType='DM')<>1) BEGIN SELECT 'WAIT_DM' EDIAction; RETURN 21; END;
UPDATE r SET legacy=m.LegacyDocumentNo,company=j.company,party=j.party,ds=j.ds,ret=0,sidate=j.dt,gross=j.gross,cust=j.cust FROM #ref r JOIN #dmref j ON j.line=r.line CROSS JOIN #h h JOIN dbo.tEDIReceivableDocumentMap m ON m.SourceCompany=h.company COLLATE DATABASE_DEFAULT AND m.SourceDocType='LIVE:Journal Entry' AND m.SourceDocumentNo=r.doc COLLATE DATABASE_DEFAULT AND m.SourceDetailKey='' AND m.LegacyDocType='DM' WHERE r.typ='Journal Entry';
END;
CREATE TABLE #ple(typ varchar(140),doc varchar(140),amt decimal(28,9),created datetime);
SET @r=N'SELECT against_voucher_type,against_voucher_no,amount,creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Payment Entry'' AND voucher_no='''+@PaymentEntry+''' AND delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #ref r CROSS JOIN #h h WHERE r.typ NOT IN ('Sales Invoice','Journal Entry') OR ISNULL(r.ret,1)<>0 OR ISNULL(r.ds,0)<>1 OR ISNULL(r.company,'')<>h.company OR ISNULL(r.party,'')<>h.party OR ISNULL(LEN(r.legacy),0) NOT BETWEEN 1 AND 10 OR r.amt IS NULL OR r.amt<=0 OR r.amt<>ROUND(r.amt,2)) BEGIN SELECT 'SOURCE_REFERENCE_REVIEW' EDIAction; RETURN; END;
SELECT doc,typ,CAST(CASE WHEN typ='Journal Entry' THEN 'DM' ELSE 'SI' END AS varchar(2)) dtype,MIN(legacy) legacy,SUM(amt) amt,MIN(sidate) sidate,MIN(gross) gross,MIN(cust) cust,CAST(0 AS decimal(28,9)) cwt INTO #wanted FROM #ref GROUP BY doc,typ;
-- Explicit invoice-linked CWT; gross reference/PLE amount is preserved.
CREATE TABLE #ded(account nvarchar(140),amount decimal(28,9),invoice varchar(140),allocated decimal(28,9));
SET @r=N'SELECT account,amount,custom_cwt_sales_invoice,custom_cwt_allocated_amount FROM '+@db+N'tabPayment Entry Deduction'+NCHAR(96)+N' WHERE parent='''+@PaymentEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ded EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #ded d WHERE d.amount IS NULL OR d.amount<=0 OR d.amount<>ROUND(d.amount,2) OR (SELECT COUNT(*) FROM dbo.tEDIReceivableAccountMap m WHERE m.SourceAccount=d.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND ((m.Treatment='CWT' AND EXISTS(SELECT 1 FROM #wanted w WHERE w.typ='Sales Invoice' AND w.doc=d.invoice AND (w.amt=d.allocated OR w.amt-d.amount=d.allocated))) OR (m.Treatment='CM' AND EXISTS(SELECT 1 FROM dbo.mCOA c WHERE c.cAcctCode=m.LegacyAccount) AND ISNULL(d.invoice,'')='' AND ISNULL(d.allocated,0)=0)))<>1) OR EXISTS(SELECT invoice FROM #ded d JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=d.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CWT' GROUP BY invoice HAVING COUNT(*)>1) OR (SELECT COUNT(*) FROM #ded d JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=d.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM')>1 BEGIN SELECT 'DEDUCTION_REVIEW' EDIAction; RETURN; END;
DECLARE @discount decimal(22,2),@cm varchar(10),@cmacct varchar(10);
SELECT @discount=ISNULL(SUM(d.amount),0) FROM #ded d JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=d.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM';
SELECT @cmacct=m.LegacyAccount FROM #ded d JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=d.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM';
SELECT @cm=LegacyDocumentNo FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@PaymentEntry AND SourceDetailKey='COLLECTION-DISCOUNT' AND LegacyDocType='CM';
UPDATE w SET cwt=ISNULL((SELECT SUM(d.amount) FROM #ded d JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=d.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CWT' WHERE d.invoice=w.doc),0) FROM #wanted w;
IF EXISTS(SELECT 1 FROM #wanted WHERE cwt>=amt) BEGIN SELECT 'CWT_AMOUNT_REVIEW' EDIAction; RETURN; END;
IF EXISTS(SELECT dtype,legacy FROM #wanted GROUP BY dtype,legacy HAVING COUNT(*)>1) OR EXISTS(SELECT 1 FROM #wanted w WHERE w.amt<>-ISNULL((SELECT SUM(p.amt) FROM #ple p WHERE p.typ=w.typ AND p.doc=w.doc),0)) OR EXISTS(SELECT 1 FROM #ple p WHERE NOT EXISTS(SELECT 1 FROM #wanted w WHERE p.typ=w.typ AND p.doc=w.doc) AND NOT(p.typ='Payment Entry' AND p.doc=@PaymentEntry)) OR EXISTS(SELECT 1 FROM #h h WHERE h.paid+ISNULL((SELECT SUM(cwt) FROM #wanted),0)+@discount<>h.allocated+h.unallocated OR h.allocated<>ISNULL((SELECT SUM(amt) FROM #wanted),0) OR h.unallocated<0 OR h.unallocated<>-ISNULL((SELECT SUM(amt) FROM #ple WHERE typ='Payment Entry' AND doc=@PaymentEntry),0)) BEGIN SELECT 'LEDGER_REVIEW' EDIAction; RETURN; END;
-- Convert gross allocation to native cash-applied amount only after PLE validation.
UPDATE #wanted SET amt=amt-cwt;
IF @maps<>1 BEGIN SELECT CASE WHEN @maps=0 THEN 'NEW_OR_MAPPING_REQUIRED' ELSE 'AMBIGUOUS_OR_MAPPING' END EDIAction,@orno LegacyOR; SELECT * FROM #wanted ORDER BY doc; RETURN; END;
IF (@discount>0 AND @cm IS NULL) OR (@discount=0 AND @cm IS NOT NULL) BEGIN SELECT 'DISCOUNT_MAPPING_REVIEW' EDIAction; RETURN; END;
IF (SELECT COUNT(*) FROM dbo.tORHed WHERE cORNo=@orno AND cstatus='ACTIVE')<>1 OR (SELECT COUNT(*) FROM dbo.tORDet WHERE cORNo=@orno)<>1 BEGIN SELECT 'HEADER_OR_INSTRUMENT_REVIEW' EDIAction; RETURN; END;
SELECT @instrument=cCheckNo FROM dbo.tORDet WHERE cORNo=@orno;
IF EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@orno AND (cCheckNo<>@instrument OR (cDocType NOT IN ('SI','DM') AND NOT(cDocType='CM' AND cDocNo=@cm AND nAmtApplied=-@discount)) OR ISNULL(nevat,0)<0)) OR (@discount>0 AND (NOT EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType='CM' AND cDocNo=@cm AND nAmtApplied=-@discount AND ISNULL(nevat,0)=0) OR NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed h JOIN dbo.tDMCMDet d ON d.cMemoNo=h.cMemoNo WHERE h.cMemoNo=@cm AND h.cMemoType='CM' AND h.cstatus='ACTIVE' AND h.nTotalAmt=@discount AND h.nAmtPaid=@discount AND d.cAcctCode=@cmacct AND d.nAmt=@discount))) BEGIN SELECT 'SPECIAL_APPLICATION_REVIEW' EDIAction; RETURN; END;
SELECT cDocType dtype,RTRIM(cDocNo) legacy,nAmtApplied amt,ISNULL(nevat,0) cwt INTO #actual FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType IN ('SI','DM');
SELECT @orno LegacyOR,@instrument Instrument,COALESCE(w.dtype,a.dtype) LegacyDocType,COALESCE(w.legacy,a.legacy) LegacySI,w.doc SourceInvoice,a.amt ExistingAmount,w.amt DesiredAmount,a.cwt ExistingCWT,w.cwt DesiredCWT,CASE WHEN a.legacy IS NULL THEN 'INSERT_CANDIDATE' WHEN w.legacy IS NULL THEN 'UNAPPLY_CANDIDATE' WHEN (a.amt<>w.amt OR a.cwt<>w.cwt) THEN 'UPDATE_CANDIDATE' ELSE 'SKIP_CANDIDATE' END ProposedAction FROM #wanted w FULL OUTER JOIN #actual a ON w.dtype=a.dtype AND w.legacy COLLATE DATABASE_DEFAULT=a.legacy COLLATE DATABASE_DEFAULT ORDER BY LegacySI;
IF @Post=0 BEGIN SELECT 'PREVIEW_ONLY' EDIAction,0 Posted; RETURN; END;
DECLARE @ns varchar(50),@prior nvarchar(max),@actualSnapshot nvarchar(max),@next nvarchar(max),@lock int,@err nvarchar(2048),@cust varchar(5),@sm varchar(2),@wh varchar(5),@dt datetime,@paid decimal(22,2),@doc varchar(10),@amt decimal(22,2),@old decimal(22,2),@sidate datetime,@applied datetime,@balance decimal(22,2),@resource nvarchar(255),@cwt decimal(22,2),@oldCWT decimal(22,2),@beforeCWT decimal(22,2),@dtype varchar(2);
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
IF EXISTS(SELECT 1 FROM dbo.tORDet2 WITH(UPDLOCK,HOLDLOCK) WHERE cORNo=@orno AND (cCheckNo<>@instrument OR (cDocType NOT IN ('SI','DM') AND NOT(cDocType='CM' AND cDocNo=@cm AND nAmtApplied=-@discount)) OR ISNULL(nevat,0)<0 OR ISNULL(nfob,0)<>0 OR ccustcode<>@cust)) RAISERROR('Special application unsupported.',16,1);
SELECT @actualSnapshot=CONVERT(nvarchar(max),(SELECT RTRIM(cDocNo) doc,CASE WHEN cDocType='DM' THEN 'DM' END dtype,nAmtApplied amt,NULLIF(nevat,0) cwt,dDocDate docdate,nDocBalance balance,nnetamt net,dApplied applied,cAppBy appby,ccustcode cust,csmcode sm FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument ORDER BY cDocNo,cDocType FOR XML RAW('app'),ROOT('applications'),TYPE));
SELECT @prior=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@ns AND DocumentNo=@PaymentEntry AND Status='Synced';
IF @prior IS NULL OR @prior<>@actualSnapshot RAISERROR('Prior application snapshot missing or legacy drift detected.',16,1);
IF EXISTS(SELECT 1 FROM #wanted w WHERE w.cust IS NULL OR w.cust<>@cust OR (w.dtype='SI' AND (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cSINo=w.legacy COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cSItype='CH' AND h.cWHCode=@wh AND h.dSIDate=w.sidate AND h.nSIAmt=w.gross AND ISNULL(h.isFOB,0)=0)<>1) OR (w.dtype='DM' AND (SELECT COUNT(*) FROM dbo.tDMCMHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cMemoNo=w.legacy COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cMemoType='DM' AND h.cstatus='ACTIVE' AND h.dMemoDate=w.sidate AND h.nTotalAmt=w.gross)<>1)) RAISERROR('Target invoice identity mismatch.',16,1);
IF EXISTS(SELECT 1 FROM #actual a WHERE NOT EXISTS(SELECT 1 FROM dbo.tORDet2 d WHERE d.cORNo=@orno AND d.cCheckNo=@instrument AND d.cDocType=a.dtype AND d.cDocNo=a.legacy COLLATE DATABASE_DEFAULT AND d.nAmtApplied=a.amt AND ISNULL(d.nevat,0)=a.cwt)) OR (SELECT COUNT(*) FROM #actual)+CASE WHEN @discount>0 THEN 1 ELSE 0 END<>(SELECT COUNT(*) FROM dbo.tORDet2 WHERE cORNo=@orno) RAISERROR('Application changed during preview.',16,1);
DECLARE changes CURSOR LOCAL FAST_FORWARD FOR SELECT COALESCE(w.dtype,a.dtype),COALESCE(w.legacy,a.legacy),w.amt,a.amt,w.cwt,a.cwt,w.sidate,(SELECT MAX(p.created) FROM #ple p WHERE p.typ=w.typ AND p.doc=w.doc) FROM #wanted w FULL OUTER JOIN #actual a ON w.dtype=a.dtype AND w.legacy COLLATE DATABASE_DEFAULT=a.legacy COLLATE DATABASE_DEFAULT WHERE w.amt IS NULL OR a.amt IS NULL OR w.amt<>a.amt OR w.cwt<>a.cwt ORDER BY CASE WHEN w.amt IS NULL THEN 0 WHEN w.amt<a.amt THEN 1 ELSE 2 END,COALESCE(w.legacy,a.legacy);
OPEN changes; FETCH NEXT FROM changes INTO @dtype,@doc,@amt,@old,@cwt,@oldCWT,@sidate,@applied;
WHILE @@FETCH_STATUS=0
BEGIN
SET @resource='EDI_LIVE_'+@dtype+'_'+UPPER(@doc);
EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Invoice lock unavailable.',16,1);
SELECT @beforeCWT=NULL,@balance=NULL;
IF @dtype='DM' SELECT @beforeCWT=0,@balance=nTotalAmt-nAmtPaid-ISNULL(nPDCamt,0) FROM dbo.tDMCMHed WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@doc AND cMemoType='DM' AND cCustCode=@cust AND cstatus='ACTIVE'; ELSE SELECT @beforeCWT=nEVAT,@balance=nSIAmt-nPaidAmt-nPDCamt-nEVAT FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@doc AND cCustCode=@cust AND cstatus='ACTIVE';
IF @beforeCWT IS NULL OR @beforeCWT<ISNULL(@oldCWT,0) OR (@amt IS NOT NULL AND @balance+ISNULL(@old,0)+ISNULL(@oldCWT,0)<@amt+@cwt)  OR (@amt IS NOT NULL AND @beforeCWT<>ISNULL(@oldCWT,0) AND (@cwt>0 OR ISNULL(@oldCWT,0)>0)) RAISERROR('Native CWT or balance review required.',16,1);
IF @amt IS NULL
 DELETE dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType=@dtype AND cDocNo=@doc AND nAmtApplied=@old AND ISNULL(nevat,0)=@oldCWT;
ELSE IF @old IS NOT NULL
 UPDATE dbo.tORDet2 SET nAmtApplied=@amt,nnetamt=@amt,nevat=@cwt WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType=@dtype AND cDocNo=@doc AND nAmtApplied=@old AND ISNULL(nevat,0)=@oldCWT;
ELSE
BEGIN
IF @dtype='SI' BEGIN SET @balance=NULL;
SELECT @balance=nSIAmt-nPaidAmt-nPDCamt-nEVAT FROM dbo.tSIHed WHERE cSINo=@doc AND cCustCode=@cust AND cstatus='ACTIVE'; END;
IF @balance IS NULL OR @balance<@amt+@cwt OR @applied IS NULL RAISERROR('Native available balance or application evidence invalid.',16,1);
INSERT dbo.tORDet2(cORNo,cCheckNo,cDocType,cDocNo,dDocDate,nDocBalance,nAmtApplied,nevat,nnetamt,ccustcode,csmcode,nfob,dApplied,cAppBy) VALUES(@orno,@instrument,@dtype,@doc,@sidate,@balance,@amt,@cwt,@amt,@cust,@sm,0,@applied,'EDI');
END;
IF @@ROWCOUNT<>1 RAISERROR('Application operation row count mismatch.',16,1);
IF @dtype='SI' AND NOT EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@doc AND nEVAT=@beforeCWT-ISNULL(@oldCWT,0)+ISNULL(@cwt,0)) RAISERROR('Native CWT result mismatch.',16,1);
IF @dtype='DM' AND NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@doc AND nTotalAmt-nAmtPaid-ISNULL(nPDCamt,0)=@balance+ISNULL(@old,0)-ISNULL(@amt,0)) RAISERROR('Native DM balance mismatch.',16,1);
FETCH NEXT FROM changes INTO @dtype,@doc,@amt,@old,@cwt,@oldCWT,@sidate,@applied;
END;
CLOSE changes; DEALLOCATE changes;
IF (SELECT COUNT(*) FROM dbo.tORDet2 WHERE cORNo=@orno)<>(SELECT COUNT(*) FROM #wanted)+CASE WHEN @discount>0 THEN 1 ELSE 0 END OR EXISTS(SELECT 1 FROM #wanted w WHERE NOT EXISTS(SELECT 1 FROM dbo.tORDet2 d WHERE d.cORNo=@orno AND d.cCheckNo=@instrument AND d.cDocType=w.dtype AND d.cDocNo=w.legacy COLLATE DATABASE_DEFAULT AND d.nAmtApplied=w.amt AND ISNULL(d.nevat,0)=w.cwt)) RAISERROR('Application result mismatch.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@orno AND cCheckNo=@instrument AND nAppliedAmt=ISNULL((SELECT SUM(amt) FROM #wanted),0)-@discount) RAISERROR('Native instrument total mismatch.',16,1);
SELECT @next=CONVERT(nvarchar(max),(SELECT RTRIM(cDocNo) doc,CASE WHEN cDocType='DM' THEN 'DM' END dtype,nAmtApplied amt,NULLIF(nevat,0) cwt,dDocDate docdate,nDocBalance balance,nnetamt net,dApplied applied,cAppBy appby,ccustcode cust,csmcode sm FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument ORDER BY cDocNo,cDocType FOR XML RAW('app'),ROOT('applications'),TYPE));
UPDATE dbo.tEDITransaction SET SyncedSnapshot=@next,LastAction=CASE WHEN @next=@prior THEN 'SKIP' ELSE 'UPDATE' END,LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName=@ns AND DocumentNo=@PaymentEntry;
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@ns,@PaymentEntry,CASE WHEN @next=@prior THEN 'SKIP' ELSE 'UPDATE' END,'Synced',GETDATE(),'Native application delta');
COMMIT;
SELECT CASE WHEN @next=@prior THEN 'SKIP' ELSE 'UPDATE' END EDIAction; RETURN 10;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END