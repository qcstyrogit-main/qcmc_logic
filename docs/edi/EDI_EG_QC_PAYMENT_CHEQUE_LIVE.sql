CREATE PROCEDURE dbo.sp_EDI_EG_PaymentEntryCheque_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @PaymentEntry varchar(140), @Post bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF @PaymentEntry IS NULL OR @PaymentEntry LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid payment identity',16,1); RETURN; END;
CREATE TABLE #p(doc varchar(140),company nvarchar(140),posting datetime,checkdate datetime,checkno nvarchar(140),issuingbank nvarchar(140),partybank nvarchar(140),receivingaccount nvarchar(140),amount decimal(28,9),allocated decimal(28,9),bankcode varchar(10),classification char(1),cleared datetime,validation varchar(40));
DECLARE @AsOfDate datetime; SET @AsOfDate=DATEADD(day,DATEDIFF(day,0,GETDATE()),0);
CREATE TABLE #instrument(doc varchar(140),company nvarchar(140),posting datetime,checkdate datetime,checkno nvarchar(140),issuingbank nvarchar(140),partybank nvarchar(140),receivingaccount nvarchar(140),amount decimal(28,9),allocated decimal(28,9),status int,mode nvarchar(140),paymenttype nvarchar(140),partytype nvarchar(140),bankparty nvarchar(140),paymentparty nvarchar(140),bankpartytype nvarchar(140));
DECLARE @ir nvarchar(max),@iq nvarchar(max);
SET @ir=N'SELECT p.name,p.company,p.posting_date,p.reference_date,p.reference_no,b.bank,p.party_bank_account,p.paid_to,p.received_amount,p.total_allocated_amount,p.docstatus,p.mode_of_payment,p.payment_type,p.party_type,b.party,p.party,b.party_type FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Entry'+NCHAR(96)+N' p LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabBank Account'+NCHAR(96)+N' b ON b.name=p.party_bank_account WHERE p.name='''+@PaymentEntry+'''';
SET @iq=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@ir,'''','''''')+''')';
INSERT #instrument EXEC sp_executesql @iq;
IF (SELECT COUNT(*) FROM #instrument)<>1 BEGIN RAISERROR('Payment not found or ambiguous',16,1); RETURN; END;

INSERT #p SELECT p.doc,p.company,p.posting,p.checkdate,p.checkno,p.issuingbank,p.partybank,p.receivingaccount,p.amount,p.allocated,CASE WHEN ISNULL(p.partybank,'')='' THEN '' ELSE m.LegacyBankCode END,
CASE WHEN p.status<>1 OR p.mode<>'Cheque' OR p.paymenttype<>'Receive' OR p.partytype<>'Customer' OR p.company<>N'QC Styropackaging Corporation' THEN NULL WHEN p.checkdate IS NULL OR p.posting IS NULL OR p.posting>@AsOfDate THEN NULL WHEN p.checkdate<=p.posting THEN 'C' WHEN p.checkdate<=@AsOfDate THEN 'G' ELSE 'D' END AS ProposedClassification,
CASE WHEN p.checkdate<=p.posting AND p.posting<=@AsOfDate THEN p.posting WHEN p.checkdate<=@AsOfDate AND p.posting<=@AsOfDate THEN p.checkdate ELSE NULL END AS ProposedClearedDate,
CASE WHEN p.status<>1 OR p.mode<>'Cheque' OR p.paymenttype<>'Receive' OR p.partytype<>'Customer' OR p.company<>N'QC Styropackaging Corporation' THEN 'INVALID_SOURCE' WHEN p.checkdate IS NULL OR p.posting IS NULL OR p.posting>@AsOfDate OR ISNULL(LEN(LTRIM(RTRIM(p.checkno))),0) NOT BETWEEN 1 AND 15 OR p.amount IS NULL OR p.amount<=0 OR p.amount<>ROUND(p.amount,2) OR p.amount<>p.allocated THEN 'INVALID_INSTRUMENT' WHEN ISNULL(p.partybank,'')='' THEN 'PREVIEW_VALID' WHEN ISNULL(p.bankparty,'')<>p.paymentparty OR ISNULL(p.bankpartytype,'')<>'Customer' THEN 'INVALID_ISSUING_BANK' WHEN m.SourceBank IS NULL THEN 'UNMAPPED_BANK' ELSE 'PREVIEW_VALID' END AS Validation
FROM #instrument p LEFT JOIN dbo.tEDIReceivableBankMap m ON m.SourceBank=p.issuingbank COLLATE DATABASE_DEFAULT AND m.Enabled=1;
IF (SELECT COUNT(*) FROM #p)<>1 OR EXISTS(SELECT 1 FROM #p WHERE validation<>'PREVIEW_VALID') BEGIN SELECT * FROM #p; RAISERROR('Cheque instrument validation failed',16,1); RETURN; END;
CREATE TABLE #s(cust varchar(140),si varchar(140),sidate datetime,gross decimal(28,9),outstanding decimal(28,9),applied decimal(28,9),refs int,deds int,taxes int,unallocated decimal(28,9),ple decimal(28,9),plecount int,created datetime,preferred varchar(140),source_si varchar(140),source_wh varchar(140));
DECLARE @r nvarchar(max),@q nvarchar(max);
SET @r=N'SELECT c.custom_legacy_qc_code,s.custom_invoice_number,s.posting_date,s.grand_total,s.outstanding_amount,r.allocated_amount,(SELECT COUNT(*) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Entry Reference'+NCHAR(96)+N' x WHERE x.parent=p.name),(SELECT COUNT(*) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Entry Deduction'+NCHAR(96)+N' x WHERE x.parent=p.name),(SELECT COUNT(*) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabAdvance Taxes and Charges'+NCHAR(96)+N' x WHERE x.parent=p.name),p.unallocated_amount,(SELECT CAST(IFNULL(SUM(l.amount),0) AS DECIMAL(28,9)) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Ledger Entry'+NCHAR(96)+N' l WHERE l.voucher_no=p.name AND l.voucher_type=''Payment Entry'' AND l.against_voucher_no=s.name AND l.against_voucher_type=''Sales Invoice'' AND l.delinked=0),(SELECT COUNT(*) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Ledger Entry'+NCHAR(96)+N' l WHERE l.voucher_no=p.name AND l.voucher_type=''Payment Entry'' AND l.delinked=0),p.creation,p.custom_ref_doc,s.name,s.set_warehouse FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Entry'+NCHAR(96)+N' p JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Entry Reference'+NCHAR(96)+N' r ON r.parent=p.name AND r.reference_doctype=''Sales Invoice'' JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=r.reference_name JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabCustomer'+NCHAR(96)+N' c ON c.name=p.party WHERE p.name='''+@PaymentEntry+''' AND p.docstatus=1 AND s.docstatus=1 AND s.is_return=0 AND s.company=p.company AND s.customer=p.party AND IFNULL(p.custom_intercompany_source_payment_entry,'''')='''' AND IFNULL(p.custom_intercompany_target_payment_entry,'''')=''''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')';
INSERT #s EXEC sp_executesql @q;
DECLARE @co nvarchar(140),@dt datetime,@cd datetime,@chk varchar(15),@bank varchar(10),@amt decimal(22,2),@type char(1),@clear datetime,@cust varchar(5),@si varchar(10),@sidate datetime,@gross decimal(22,2),@created datetime,@preferred varchar(140),@sm char(2),@or varchar(10),@lock int,@err nvarchar(2048);
SELECT @co=company,@dt=posting,@cd=checkdate,@chk=checkno,@bank=bankcode,@amt=amount,@type=classification,@clear=cleared FROM #p;
IF (SELECT COUNT(*) FROM #s)<>1 OR EXISTS(SELECT 1 FROM #s WHERE ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR ISNULL(LEN(si),0) NOT BETWEEN 1 AND 10 OR refs<>1 OR deds<>0 OR taxes<>0 OR unallocated<>0 OR applied<>@amt OR gross<>@amt OR outstanding<>0 OR ple<>-@amt OR plecount<>1) BEGIN RAISERROR('Only independent full single-SI cheque with no deductions supported',16,1); RETURN; END;
SELECT @cust=cust,@si=si,@sidate=sidate,@gross=gross,@created=created,@preferred=preferred FROM #s;
DECLARE @sourcewh varchar(140),@wh varchar(5); SELECT @sourcewh=source_wh FROM #s;
EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@sourcewh,@LegacyWarehouse=@wh OUTPUT,@LegacyCustomer=@cust;
IF @wh IS NULL BEGIN RAISERROR('Unmapped cheque warehouse.',16,1); RETURN; END;

IF @Post IS NULL OR @@TRANCOUNT<>0 OR @PaymentEntry NOT LIKE 'ACC-REC-%' BEGIN RAISERROR('Invalid cheque posting request or unsupported warehouse.',16,1); RETURN; END;
DECLARE @sourceSI varchar(140),@ready bit,@tracked bit,@modeReady bit,@resource nvarchar(255),@currentOR varchar(10);
SELECT @sourceSI=source_si FROM #s;
SET @ready=0; SET @tracked=0; SET @modeReady=0;
IF EXISTS(SELECT 1 FROM dbo.tEDIReceivableModeMap WHERE SourceMode='Cheque' AND Treatment='CHEQUE' AND Enabled=1) AND EXISTS(SELECT 1 FROM #p p JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=p.receivingaccount COLLATE DATABASE_DEFAULT JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE m.Enabled=1 AND m.Treatment IN ('CHEQUE','PDC')) SET @modeReady=1;
IF EXISTS(SELECT 1 FROM dbo.tEDISettings s WHERE s.IntegrationName='PaymentEntryCheque_QC_LIVE' AND s.Enabled=1 AND @dt>=s.CutoverDate AND s.SourceWarehouse=@sourcewh AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tSIHed h JOIN dbo.tDRHed d ON d.cDRNo=h.cDRNo WHERE h.cSINo=@si AND d.cSONo=s.PilotOrder))) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@sourceSI AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) AND (SELECT COUNT(*) FROM dbo.tSIHed WHERE cSINo=@si AND cCustCode=@cust AND cstatus='ACTIVE' AND cSItype='CH' AND cWHCode=@wh AND nSIAmt=@gross AND ISNULL(isFOB,0)=0)=1 SET @tracked=1;
SELECT @currentOR=LegacyDocumentNo FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=@co AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@PaymentEntry AND SourceDetailKey='' AND LegacyDocType='OR';
IF @Post=0 BEGIN SELECT 'PREVIEW' EDIAction,@PaymentEntry SourcePayment,@sourceSI SourceInvoice,@si LegacySI,@amt Amount,@type ProposedClassification,@clear ProposedClearedDate,@bank BankCode,@tracked TrackedLiveSI,@modeReady ModeAndAccountReady,@ready PostingEnabled,@currentOR ExistingOR; RETURN; END;
IF @ready<>1 OR @tracked<>1 OR @modeReady<>1 BEGIN RAISERROR('Live cheque posting disabled, mapping not approved, exempt identity or untracked invoice.',16,1); RETURN; END;
BEGIN TRY
BEGIN TRANSACTION;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Receipt lock unavailable.',16,1);
SET @resource='EDI_LIVE_SI_'+UPPER(@si);
EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Invoice lock unavailable.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings s WITH(UPDLOCK,HOLDLOCK) WHERE s.IntegrationName='PaymentEntryCheque_QC_LIVE' AND s.Enabled=1 AND @dt>=s.CutoverDate AND s.SourceWarehouse=@sourcewh AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tSIHed h JOIN dbo.tDRHed d ON d.cDRNo=h.cDRNo WHERE h.cSINo=@si AND d.cSONo=s.PilotOrder))) OR NOT EXISTS(SELECT 1 FROM dbo.tEDIReceivableModeMap WITH(UPDLOCK,HOLDLOCK) WHERE SourceMode='Cheque' AND Treatment='CHEQUE' AND Enabled=1) RAISERROR('Live cheque posting disabled.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@sourceSI AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) OR (SELECT COUNT(*) FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@si AND cCustCode=@cust AND cstatus='ACTIVE' AND cSItype='CH' AND cWHCode=@wh AND nSIAmt=@gross AND ISNULL(isFOB,0)=0)<>1 RAISERROR('Tracked live invoice mismatch.',16,1);
SELECT @sm=cSMCode FROM dbo.tSIHed WHERE cSINo=@si;
CREATE TABLE #n(LegacyDocumentNo varchar(10),EDIAction varchar(20));
INSERT #n EXEC dbo.sp_EDI_EG_ReserveReceivableNumber @SourceCompany=@co,@SourceDocType='LIVE:Payment Entry',@SourceDocumentNo=@PaymentEntry,@LegacyDocType='OR',@Reserve=1;
SELECT @or=LegacyDocumentNo FROM #n;
IF @or IS NULL OR EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@or AND (SourceCompany<>@co OR SourceDocType<>'LIVE:Payment Entry' OR SourceDocumentNo<>@PaymentEntry OR SourceDetailKey<>'' OR LegacyDocType<>'OR')) RAISERROR('Receipt ownership mismatch.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORHed WHERE cORNo=@or)
BEGIN
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='PaymentEntryCheque_QC_LIVE' AND DocumentNo=@PaymentEntry AND Status='Synced' AND LastAction='INSERT' AND SyncedSnapshot=@or) OR (SELECT COUNT(*) FROM dbo.tORHed WHERE cORNo=@or AND cCustCode=@cust AND cSMCode=@sm AND cWhouse=@wh AND dORDate=@dt AND cstatus='ACTIVE' AND nevat=0)<>1 OR (SELECT COUNT(*) FROM dbo.tORDet WHERE cORNo=@or)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@or AND cCheckNo=@chk AND cBankCode=@bank AND dCheckDate=@cd AND nAmt=@amt AND nAppliedAmt=@amt AND cType IN ('C','D','G')) OR (SELECT COUNT(*) FROM dbo.tORDet2 WHERE cORNo=@or)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@or AND cCheckNo=@chk AND cDocType='SI' AND cDocNo=@si AND dDocDate=@sidate AND nDocBalance=@gross AND nAmtApplied=@amt AND nevat=0 AND nfob=0 AND ccustcode=@cust AND csmcode=@sm) RAISERROR('Tracked cheque differs or has bounced; review required.',16,1);
COMMIT; SELECT 'SKIP' EDIAction,@or LegacyOR; RETURN;
END;
-- Matured but previously unposted PDC requires actual clearing evidence, not date alone.
IF @type NOT IN ('C','D') RAISERROR('Previously matured unposted cheque requires clearing review.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='PaymentEntryCheque_QC_LIVE' AND DocumentNo=@PaymentEntry AND Status='Synced') OR EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@or OR (cDocType='SI' AND cDocNo=@si)) OR EXISTS(SELECT 1 FROM dbo.tORHed_EDI WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cDocType='SI' AND cDocNo=@si) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSINo=@si) OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si AND nPaidAmt=0 AND nPDCamt=0 AND nEVAT=0) RAISERROR('Prior application, tracked receipt missing or collision.',16,1);
INSERT dbo.tORHed(cORNo,dORDate,cCustCode,cSMCode,cWhouse,cuserid,dentry,cstatus,nevat,cremarks) VALUES(@or,@dt,@cust,@sm,@wh,'EDI',@created,'ACTIVE',0,'ERPNext EDI cheque');
INSERT dbo.tORDet(cORNo,cCheckNo,cBankCode,dCheckDate,nAmt,nAppliedAmt,cType,dDateCleared,cadvance) VALUES(@or,@chk,@bank,@cd,@amt,0,@type,@clear,'');
INSERT dbo.tORDet2(cORNo,cCheckNo,cDocType,cDocNo,dDocDate,nDocBalance,nAmtApplied,nevat,nnetamt,ccustcode,csmcode,nfob,dApplied,cAppBy) VALUES(@or,@chk,'SI',@si,@sidate,@gross,@amt,0,@amt,@cust,@sm,0,@dt,'EDI');
IF NOT EXISTS(SELECT 1 FROM dbo.tORDet WHERE cORNo=@or AND cCheckNo=@chk AND nAppliedAmt=@amt AND cType=@type) OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si AND nPaidAmt=CASE WHEN @type='C' THEN @amt ELSE 0 END AND nPDCamt=CASE WHEN @type='D' THEN @amt ELSE 0 END AND nEVAT=0 AND nSIAmt-nPaidAmt-nPDCamt-nEVAT=0) RAISERROR('Native cheque result mismatch.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='PaymentEntryCheque_QC_LIVE' AND DocumentNo=@PaymentEntry) UPDATE dbo.tEDITransaction SET SyncedSnapshot=@or,LastAction='INSERT',Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='PaymentEntryCheque_QC_LIVE' AND DocumentNo=@PaymentEntry;
ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('PaymentEntryCheque_QC_LIVE',@PaymentEntry,@or,'INSERT','Synced',GETDATE(),GETDATE(),0);
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('PaymentEntryCheque_QC_LIVE',@PaymentEntry,'INSERT','Synced',GETDATE(),'Native trigger-backed cheque receipt');
IF 1=1
BEGIN
DECLARE @appSnapshot nvarchar(max);
SELECT @appSnapshot=CONVERT(nvarchar(max),(SELECT RTRIM(cDocNo) doc,nAmtApplied amt,dDocDate docdate,nDocBalance balance,nnetamt net,dApplied applied,cAppBy appby,ccustcode cust,csmcode sm FROM dbo.tORDet2 WHERE cORNo=@or AND cCheckNo=@chk ORDER BY cDocNo FOR XML RAW('app'),ROOT('applications'),TYPE));
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='ORApplications_QC_LIVE' AND DocumentNo=@PaymentEntry) RAISERROR('Unexpected prior application snapshot.',16,1);
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('ORApplications_QC_LIVE',@PaymentEntry,@appSnapshot,'INSERT','Synced',GETDATE(),GETDATE(),0);
END;
COMMIT; SELECT 'INSERT' EDIAction,@or LegacyOR;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END