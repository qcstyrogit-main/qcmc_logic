CREATE PROCEDURE dbo.sp_EDI_EG_SyncCreditApplications_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @CreditNote varchar(140), @Post bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF @Post IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid execution context.',16,1); RETURN; END;
IF DB_NAME()<>'ARIS' OR @CreditNote IS NULL OR @CreditNote NOT LIKE 'ACC-SINV-%' OR @CreditNote LIKE '%[^A-Za-z0-9-]%' BEGIN RAISERROR('Invalid credit identity.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@cust char(5),@party varchar(140),@gross decimal(22,2),@remaining decimal(22,2),@legacy varchar(10),@kind varchar(2),@ar nvarchar(140);
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
CREATE TABLE #h(company nvarchar(140),party varchar(140),cust varchar(140),ds int,ret int,grand decimal(28,9),outstanding decimal(28,9),acct nvarchar(140),currency varchar(10));
SET @r=N'SELECT s.company,s.customer,c.custom_legacy_qc_code,s.docstatus,s.is_return,s.grand_total,s.outstanding_amount,s.debit_to,s.currency FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@CreditNote+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #h EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)<>1 OR EXISTS(SELECT 1 FROM #h WHERE company<>N'QC Styropackaging Corporation' OR ds<>1 OR ret<>1 OR currency<>'PHP' OR grand>=0 OR grand<>ROUND(grand,2) OR outstanding<grand OR outstanding>0 OR outstanding<>ROUND(outstanding,2) OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5) BEGIN RAISERROR('Submitted mapped customer credit required.',16,1); RETURN; END;
SELECT @party=party,@cust=cust,@gross=-grand,@remaining=-outstanding,@ar=acct FROM #h;
DECLARE @mappingCount int,@creditTracked bit;
SELECT @mappingCount=COUNT(*) FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Sales Invoice' AND SourceDocumentNo=@CreditNote AND LegacyDocType IN ('CM','SR');
IF @mappingCount>1 BEGIN RAISERROR('Ambiguous live CM/SR mapping.',16,1); RETURN; END;
SELECT @legacy=LegacyDocumentNo,@kind=LegacyDocType FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Sales Invoice' AND SourceDocumentNo=@CreditNote AND LegacyDocType IN ('CM','SR');
SET @creditTracked=0;
IF @legacy IS NOT NULL AND EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName=CASE @kind WHEN 'CM' THEN 'CreditMemo_QC_LIVE' ELSE 'SalesReturn_QC_LIVE' END AND DocumentNo=@CreditNote AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@legacy)
AND ((@kind='CM' AND (SELECT COUNT(*) FROM dbo.tDMCMHed WHERE cMemoNo=@legacy AND cMemoType='CM' AND cCustCode=@cust AND nTotalAmt=@gross AND cstatus='ACTIVE')=1) OR (@kind='SR' AND (SELECT COUNT(*) FROM dbo.tSaleRetHed WHERE cSRNo=@legacy AND cCustCode=@cust AND nsramt=@gross AND cstatus='ACTIVE')=1)) SET @creditTracked=1;
CREATE TABLE #p(typ varchar(140),doc varchar(140),party varchar(140),ptype varchar(140),acct nvarchar(140),amount decimal(28,9),target_company nvarchar(140),target_customer varchar(140),target_ds int,target_return int,target_si varchar(140),target_date datetime,target_gross decimal(28,9),target_outstanding decimal(28,9),target_acct nvarchar(140),target_currency varchar(10),ledger_id varchar(140),ledger_posting datetime,ledger_created datetime);
SET @r=N'SELECT p.against_voucher_type,p.against_voucher_no,p.party,p.party_type,p.account,p.amount,s.company,s.customer,s.docstatus,s.is_return,s.custom_invoice_number,s.posting_date,s.grand_total,s.outstanding_amount,s.debit_to,s.currency,p.name,p.posting_date,p.creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' p LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=p.against_voucher_no AND p.against_voucher_type=''Sales Invoice'' WHERE p.voucher_type=''Sales Invoice'' AND p.voucher_no='''+@CreditNote+''' AND p.delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #p EXEC sp_executesql @q;
-- ERPNext reconciliation creates a balanced Credit Note Journal Entry, not a replacement source PLE.
CREATE TABLE #recon(jv varchar(140),company nvarchar(140),ds int,vt varchar(140),typ varchar(140),doc varchar(140),party varchar(140),ptype varchar(140),acct nvarchar(140),amount decimal(28,9),target_company nvarchar(140),target_customer varchar(140),target_ds int,target_return int,target_si varchar(140),target_date datetime,target_gross decimal(28,9),target_outstanding decimal(28,9),target_acct nvarchar(140),target_currency varchar(10),ledger_id varchar(140),ledger_posting datetime,ledger_created datetime);
SET @r=N'SELECT p.voucher_no,j.company,j.docstatus,j.voucher_type,p.against_voucher_type,p.against_voucher_no,p.party,p.party_type,p.account,p.amount,s.company,s.customer,s.docstatus,s.is_return,s.custom_invoice_number,s.posting_date,s.grand_total,s.outstanding_amount,s.debit_to,s.currency,p.name,p.posting_date,p.creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' p JOIN '+@db+N'tabJournal Entry'+NCHAR(96)+N' j ON j.name=p.voucher_no LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=p.against_voucher_no AND p.against_voucher_type=''Sales Invoice'' WHERE p.voucher_type=''Journal Entry'' AND p.delinked=0 AND EXISTS(SELECT 1 FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' x WHERE x.voucher_type=''Journal Entry'' AND x.voucher_no=p.voucher_no AND x.against_voucher_type=''Sales Invoice'' AND x.against_voucher_no='''+@CreditNote+''' AND x.delinked=0)';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #recon EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #recon WHERE ds<>1 OR vt<>'Credit Note' OR company<>N'QC Styropackaging Corporation' OR ISNULL(typ,'')<>'Sales Invoice' OR ISNULL(party,'')<>@party OR ISNULL(ptype,'')<>'Customer' OR ISNULL(acct,'')<>@ar OR amount IS NULL OR amount=0 OR amount<>ROUND(amount,2) OR (doc=@CreditNote AND amount<=0) OR (doc<>@CreditNote AND (amount>=0 OR ISNULL(target_return,1)<>0))) OR EXISTS(SELECT jv FROM #recon GROUP BY jv HAVING SUM(amount)<>0 OR COUNT(DISTINCT CASE WHEN amount>0 THEN doc END)<>1 OR SUM(CASE WHEN doc=@CreditNote THEN amount ELSE 0 END)<=0) BEGIN RAISERROR('Unbalanced or ambiguous reconciliation Journal Entry.',16,1); RETURN; END;
-- Preserve original negative credit ledger; apply the positive self offset and negative target allocations.
INSERT #p(typ,doc,party,ptype,acct,amount,target_company,target_customer,target_ds,target_return,target_si,target_date,target_gross,target_outstanding,target_acct,target_currency,ledger_id,ledger_posting,ledger_created)
SELECT typ,doc,party,ptype,acct,amount,target_company,target_customer,target_ds,target_return,target_si,target_date,target_gross,target_outstanding,target_acct,target_currency,ledger_id,ledger_posting,ledger_created FROM #recon;

IF NOT EXISTS(SELECT 1 FROM #p) OR EXISTS(SELECT 1 FROM #p WHERE typ<>'Sales Invoice' OR party<>@party OR ptype<>'Customer' OR acct<>@ar OR amount IS NULL OR amount=0 OR (doc<>@CreditNote AND amount>=0) OR amount<>ROUND(amount,2) OR target_company IS NULL OR target_company<>N'QC Styropackaging Corporation' OR target_customer<>@party OR target_ds<>1 OR target_acct<>@ar OR target_currency<>'PHP' OR (doc<>@CreditNote AND (target_return<>0 OR ISNULL(LEN(target_si),0) NOT BETWEEN 1 AND 10 OR target_gross<=0 OR target_outstanding<0 OR target_outstanding>target_gross))) OR (SELECT SUM(amount) FROM #p)<>-@gross OR ISNULL((SELECT SUM(amount) FROM #p WHERE doc=@CreditNote),0)<>-@remaining BEGIN RAISERROR('Unsupported or inconsistent active PLE application evidence.',16,1); RETURN; END;
IF EXISTS(SELECT doc FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_gross HAVING -SUM(amount)>target_gross) BEGIN RAISERROR('Credit exceeds target invoice.',16,1); RETURN; END;

SELECT doc TargetInvoice,target_si LegacySI,target_date InvoiceDate,target_gross InvoiceGross,target_outstanding CurrentERPOutstanding,-SUM(amount) DesiredAppliedAmount,MIN(ledger_created) FirstPLECreated,MAX(ledger_created) LastPLECreated,MIN(ledger_posting) FirstPLEPostingDate,MAX(ledger_posting) LastPLEPostingDate,COUNT(*) SourceLedgerRows
INTO #applications FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_si,target_date,target_gross,target_outstanding;

IF EXISTS(SELECT LegacySI FROM #applications GROUP BY LegacySI HAVING COUNT(*)>1) RAISERROR('Ambiguous target invoice number.',16,1);
CREATE TABLE #actual(si varchar(10) COLLATE DATABASE_DEFAULT PRIMARY KEY,dt datetime,balance decimal(22,2),amt decimal(22,2),applied datetime);
IF @kind='CM' INSERT #actual SELECT RTRIM(cDocNo),cDocDate,nDocAmt,nAppliedAmt,dApplied FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND cDocType='SI';
IF @kind='SR' INSERT #actual SELECT RTRIM(cSINo),dSIDate,nSIamt,nAppliedAmt,dApplied FROM dbo.tSaleRetDet2 WHERE cSRNo=@legacy;
IF @Post=0 BEGIN
SELECT @CreditNote SourceCredit,@kind LegacyType,@legacy LegacyCredit,@gross CreditTotal,@remaining RemainingCredit,@creditTracked CreditTracked,CASE WHEN @creditTracked=0 THEN 'WAIT_CREDIT_MAPPING' ELSE 'APPLICATION_DELTA_PREVIEW' END EDIAction;
SELECT COALESCE(a.LegacySI COLLATE DATABASE_DEFAULT,d.si) LegacySI,d.amt ExistingAmount,a.DesiredAppliedAmount DesiredAmount,CASE WHEN d.si IS NULL THEN 'INSERT' WHEN a.LegacySI IS NULL THEN 'DELETE' WHEN a.DesiredAppliedAmount<>d.amt THEN 'UPDATE' ELSE 'SKIP' END ProposedAction FROM #applications a FULL OUTER JOIN #actual d ON d.si=a.LegacySI COLLATE DATABASE_DEFAULT;
RETURN; END;
IF @creditTracked<>1 OR LOWER(SYSTEM_USER) IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') BEGIN RAISERROR('Credit not tracked or exempt identity.',16,1); RETURN; END;
DECLARE @integration varchar(50),@ns varchar(50),@lock int,@err nvarchar(2048),@prior nvarchar(max),@old nvarchar(max),@new nvarchar(max),@si varchar(10),@dt datetime,@amt decimal(22,2),@before decimal(22,2),@balance decimal(22,2),@applied datetime,@action varchar(10),@creditDate datetime,@paid decimal(22,2),@pdc decimal(22,2);
SET @integration=CASE @kind WHEN 'CM' THEN 'CreditMemo_QC_LIVE' ELSE 'SalesReturn_QC_LIVE' END;
SET @ns='CreditApplications_QC_LIVE';
BEGIN TRY
BEGIN TRAN;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Credit lock unavailable.',16,1);
IF @kind='CM' SELECT @creditDate=dMemoDate,@paid=nAmtPaid,@pdc=nPDCamt FROM dbo.tDMCMHed WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@legacy AND cMemoType='CM' AND cCustCode=@cust AND nTotalAmt=@gross AND cstatus='ACTIVE' AND cuserid='EDI';
ELSE SELECT @creditDate=dSRDate,@paid=nPaidAmt,@pdc=nPDCamt FROM dbo.tSaleRetHed WITH(UPDLOCK,HOLDLOCK) WHERE cSRNo=@legacy AND cCustCode=@cust AND nsramt=@gross AND cstatus='ACTIVE' AND cuserid='EDI';
IF @creditDate IS NULL OR NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@ns AND Enabled=1 AND CutoverDate<=@creditDate AND PilotOrder IS NULL) RAISERROR('Credit applications disabled.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND DocumentNo=@CreditNote AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@legacy) RAISERROR('Credit ownership changed.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORDet2 a JOIN dbo.tORHed h ON h.cORNo=a.cORNo AND h.cstatus<>'CANCELLED' WHERE a.cDocType=@kind AND a.cDocNo=@legacy) OR (@kind='CM' AND EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND cDocType<>'SI')) RAISERROR('Other credit applications require review.',16,1);
DELETE #actual;
IF @kind='CM' INSERT #actual SELECT RTRIM(cDocNo),cDocDate,nDocAmt,nAppliedAmt,dApplied FROM dbo.tDMCMDet2 WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@legacy AND cDocType='SI';
IF @kind='SR' INSERT #actual SELECT RTRIM(cSINo),dSIDate,nSIamt,nAppliedAmt,dApplied FROM dbo.tSaleRetDet2 WITH(UPDLOCK,HOLDLOCK) WHERE cSRNo=@legacy;
SELECT @old=CONVERT(nvarchar(max),(SELECT si,dt,balance,amt,applied FROM #actual ORDER BY si FOR XML RAW('app'),ROOT('applications'),TYPE));
SELECT @prior=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@ns AND DocumentNo=@CreditNote AND Status='Synced';
IF @prior IS NULL OR @prior<>@old OR ISNULL(@paid,-1)<>ISNULL((SELECT SUM(amt) FROM #actual),0) OR ISNULL(@pdc,-1)<>0 RAISERROR('Prior snapshot or native credit balance mismatch.',16,1);
IF EXISTS(SELECT 1 FROM #applications a WHERE (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cSINo=a.LegacySI COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cSItype='CH' AND h.dSIDate=a.InvoiceDate AND h.nSIAmt=a.InvoiceGross AND ISNULL(h.isFOB,0)=0)<>1) RAISERROR('Target invoice identity mismatch.',16,1);
DECLARE delta CURSOR LOCAL FAST_FORWARD FOR SELECT COALESCE(a.LegacySI COLLATE DATABASE_DEFAULT,d.si),a.InvoiceDate,a.DesiredAppliedAmount,d.amt,a.LastPLECreated,CASE WHEN d.si IS NULL THEN 'INSERT' WHEN a.LegacySI IS NULL THEN 'DELETE' ELSE 'UPDATE' END FROM #applications a FULL OUTER JOIN #actual d ON d.si=a.LegacySI COLLATE DATABASE_DEFAULT WHERE d.si IS NULL OR a.LegacySI IS NULL OR a.DesiredAppliedAmount<>d.amt ORDER BY CASE WHEN a.LegacySI IS NULL THEN 0 WHEN a.DesiredAppliedAmount<d.amt THEN 1 ELSE 2 END,COALESCE(a.LegacySI COLLATE DATABASE_DEFAULT,d.si);
OPEN delta; FETCH NEXT FROM delta INTO @si,@dt,@amt,@before,@applied,@action;
WHILE @@FETCH_STATUS=0 BEGIN
IF @action<>'DELETE' BEGIN
SET @balance=NULL;
SELECT @balance=nSIAmt-nPaidAmt-nPDCamt-nEVAT FROM dbo.tSIHed WHERE cSINo=@si AND cCustCode=@cust AND cstatus='ACTIVE';
IF @balance IS NULL OR @balance+ISNULL(@before,0)<@amt OR @applied IS NULL RAISERROR('Invoice available balance or application date invalid.',16,1);
END;
IF @kind='CM' BEGIN
IF @action='DELETE' DELETE dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND cDocType='SI' AND cDocNo=@si;
ELSE IF @action='UPDATE' UPDATE dbo.tDMCMDet2 SET nAppliedAmt=@amt WHERE cMemoNo=@legacy AND cDocType='SI' AND cDocNo=@si;
ELSE INSERT dbo.tDMCMDet2(cMemoNo,cDocType,cDocNo,cDocDate,nDocAmt,nAppliedAmt,dApplied) VALUES(@legacy,'SI',@si,@dt,@balance,@amt,@applied);
IF @@ROWCOUNT<>1 RAISERROR('CM application row mismatch.',16,1);
END ELSE BEGIN
IF @action='DELETE' DELETE dbo.tSaleRetDet2 WHERE cSRNo=@legacy AND cSINo=@si;
ELSE IF @action='UPDATE' UPDATE dbo.tSaleRetDet2 SET nAppliedAmt=@amt WHERE cSRNo=@legacy AND cSINo=@si;
ELSE INSERT dbo.tSaleRetDet2(cSRNo,cSINo,dSIDate,nSIamt,nAppliedAmt,dApplied,cuserid) VALUES(@legacy,@si,@dt,@balance,@amt,@applied,'EDI');
IF @@ROWCOUNT<>1 RAISERROR('SR application row mismatch.',16,1);
END;
FETCH NEXT FROM delta INTO @si,@dt,@amt,@before,@applied,@action;
END;
CLOSE delta; DEALLOCATE delta;
DELETE #actual;
IF @kind='CM' INSERT #actual SELECT RTRIM(cDocNo),cDocDate,nDocAmt,nAppliedAmt,dApplied FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND cDocType='SI';
IF @kind='SR' INSERT #actual SELECT RTRIM(cSINo),dSIDate,nSIamt,nAppliedAmt,dApplied FROM dbo.tSaleRetDet2 WHERE cSRNo=@legacy;
IF (SELECT COUNT(*) FROM #actual)<>(SELECT COUNT(*) FROM #applications) OR EXISTS(SELECT 1 FROM #applications a WHERE NOT EXISTS(SELECT 1 FROM #actual d WHERE d.si=a.LegacySI COLLATE DATABASE_DEFAULT AND d.amt=a.DesiredAppliedAmount)) RAISERROR('Credit application delta mismatch.',16,1);
IF @kind='CM' SELECT @paid=nAmtPaid FROM dbo.tDMCMHed WHERE cMemoNo=@legacy;
ELSE SELECT @paid=nPaidAmt FROM dbo.tSaleRetHed WHERE cSRNo=@legacy;
IF ISNULL(@paid,-1)<>@gross-@remaining RAISERROR('Native credit total mismatch.',16,1);
SELECT @new=CONVERT(nvarchar(max),(SELECT si,dt,balance,amt,applied FROM #actual ORDER BY si FOR XML RAW('app'),ROOT('applications'),TYPE));
UPDATE dbo.tEDITransaction SET SyncedSnapshot=@new,LastAction=CASE WHEN @new=@old THEN 'SKIP' ELSE 'UPDATE' END,LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName=@ns AND DocumentNo=@CreditNote;
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@ns,@CreditNote,CASE WHEN @new=@old THEN 'SKIP' ELSE 'UPDATE' END,'Synced',GETDATE(),'Native credit application delta');
COMMIT; SELECT CASE WHEN @new=@old THEN 'SKIP' ELSE 'UPDATE' END EDIAction,@legacy LegacyCredit; RETURN 10;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END