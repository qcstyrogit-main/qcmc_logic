CREATE PROCEDURE dbo.sp_EDI_EG_PreviewLiveCreditApplication
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @CreditNote varchar(140) AS
BEGIN
SET NOCOUNT ON;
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
IF NOT EXISTS(SELECT 1 FROM #p) OR EXISTS(SELECT 1 FROM #p WHERE typ<>'Sales Invoice' OR party<>@party OR ptype<>'Customer' OR acct<>@ar OR amount>=0 OR amount<>ROUND(amount,2) OR target_company IS NULL OR target_company<>N'QC Styropackaging Corporation' OR target_customer<>@party OR target_ds<>1 OR target_acct<>@ar OR target_currency<>'PHP' OR (doc<>@CreditNote AND (target_return<>0 OR ISNULL(LEN(target_si),0) NOT BETWEEN 1 AND 10 OR target_gross<=0 OR target_outstanding<0 OR target_outstanding>target_gross))) OR (SELECT SUM(amount) FROM #p)<>-@gross OR ISNULL((SELECT SUM(amount) FROM #p WHERE doc=@CreditNote),0)<>-@remaining BEGIN RAISERROR('Unsupported or inconsistent active PLE application evidence.',16,1); RETURN; END;
IF EXISTS(SELECT doc FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_gross HAVING -SUM(amount)>target_gross) BEGIN RAISERROR('Credit exceeds target invoice.',16,1); RETURN; END;

SELECT doc TargetInvoice,target_si LegacySI,target_date InvoiceDate,target_gross InvoiceGross,target_outstanding CurrentERPOutstanding,-SUM(amount) DesiredAppliedAmount,MIN(ledger_created) FirstPLECreated,MAX(ledger_created) LastPLECreated,MIN(ledger_posting) FirstPLEPostingDate,MAX(ledger_posting) LastPLEPostingDate,COUNT(*) SourceLedgerRows
INTO #applications FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_si,target_date,target_gross,target_outstanding;
SELECT a.*,
CASE WHEN EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesInvoice_QC_LIVE' AND x.DocumentNo=a.TargetInvoice COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction IN ('INSERT','UPDATE') AND LEFT(x.SyncedSnapshot,CHARINDEX('|',x.SyncedSnapshot+'|')-1)=a.LegacySI COLLATE DATABASE_DEFAULT) AND (SELECT COUNT(*) FROM dbo.tSIHed h WHERE h.cSINo=a.LegacySI COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.nSIAmt=a.InvoiceGross)=1 THEN 1 ELSE 0 END TargetTracked,
(SELECT h.nSIAmt-h.nPaidAmt-h.nPDCamt-h.nEVAT FROM dbo.tSIHed h WHERE h.cSINo=a.LegacySI COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE') CurrentLegacyBalance,
CASE WHEN @kind='CM' THEN (SELECT SUM(d.nAppliedAmt) FROM dbo.tDMCMDet2 d WHERE d.cMemoNo=@legacy AND d.cDocType='SI' AND d.cDocNo=a.LegacySI COLLATE DATABASE_DEFAULT) WHEN @kind='SR' THEN (SELECT SUM(d.nAppliedAmt) FROM dbo.tSaleRetDet2 d WHERE d.cSRNo=@legacy AND d.cSINo=a.LegacySI COLLATE DATABASE_DEFAULT) END ExistingLegacyApplication
INTO #compare FROM #applications a;
SELECT @CreditNote SourceCredit,@kind LegacyType,@legacy LegacyCredit,@gross CreditTotal,@remaining RemainingCredit,@gross-@remaining DesiredAppliedTotal,@creditTracked CreditTracked,
 CASE WHEN @gross=@remaining THEN 'UNAPPLIED' WHEN @creditTracked=0 THEN 'WAIT_CREDIT_MAPPING' WHEN EXISTS(SELECT 1 FROM #compare WHERE TargetTracked=0) THEN 'WAIT_TARGET_SI' ELSE 'APPLICATION_REVIEW' END EDIAction;
SELECT *,DesiredAppliedAmount-ISNULL(ExistingLegacyApplication,0) DeltaAmount,CASE WHEN TargetTracked=0 THEN 'WAIT_TARGET_SI' WHEN ExistingLegacyApplication=DesiredAppliedAmount THEN 'AMOUNT_MATCH' WHEN ISNULL(ExistingLegacyApplication,0)>DesiredAppliedAmount THEN 'APPLICATION_REMOVAL_REVIEW' WHEN ExistingLegacyApplication IS NULL AND CurrentLegacyBalance>=DesiredAppliedAmount THEN 'NEW_APPLICATION_REVIEW' ELSE 'APPLICATION_CHANGE_REVIEW' END ReviewStatus FROM #compare ORDER BY TargetInvoice;
SELECT ledger_id,doc TargetInvoice,amount,ledger_posting,ledger_created FROM #p ORDER BY ledger_created,ledger_id;
END
