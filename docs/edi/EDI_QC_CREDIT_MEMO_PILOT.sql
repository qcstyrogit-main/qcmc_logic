CREATE PROCEDURE dbo.sp_EDI_CreditMemoPilot @CreditNote varchar(140), @Stage bit=0 AS
BEGIN
 SET NOCOUNT ON; SET XACT_ABORT ON;
 IF DB_NAME()<>'ARIS' OR @CreditNote IS NULL OR @CreditNote NOT LIKE 'ACC-SINV-%' OR @CreditNote LIKE '%[^A-Za-z0-9-]%' OR @Stage IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid credit memo pilot identity or transaction.',16,1); RETURN; END;
 DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@cust char(5),@sm char(2),@si varchar(10),@source varchar(140),@cm varchar(10),@amt decimal(22,2),@dt datetime,@created datetime,@ar nvarchar(140),@status int,@lock int,@err nvarchar(2048);
 SET @db=NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96);
 CREATE TABLE #src(company nvarchar(140),cust varchar(140),ds int,isret int,stock int,selfout int,grand decimal(28,9),outstanding decimal(28,9),posting datetime,created datetime,original varchar(140),legacysi varchar(140),originalstatus int,ar nvarchar(140),sle int,physical int,itemcount int);
 SET @r=N'SELECT s.company,c.custom_legacy_qc_code,s.docstatus,s.is_return,s.update_stock,s.update_outstanding_for_self,s.grand_total,s.outstanding_amount,s.posting_date,s.creation,o.name,o.custom_invoice_number,o.docstatus,s.debit_to,(SELECT COUNT(*) FROM '+@db+N'tabStock Ledger Entry'+NCHAR(96)+N' x WHERE x.voucher_type=''Sales Invoice'' AND x.voucher_no=s.name AND x.is_cancelled=0),(SELECT COUNT(*) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i JOIN '+@db+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent=s.name AND d.is_return=1),(SELECT COUNT(*) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against AND o.company=s.company AND o.customer=s.customer AND o.is_return=0 JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@CreditNote+'''';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #src EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #src)<>1 OR EXISTS(SELECT 1 FROM #src WHERE company<>N'QC Styropackaging Corporation' OR ds<>1 OR isret<>1 OR stock<>0 OR selfout<>1 OR grand>=0 OR grand<>ROUND(grand,2) OR outstanding<>grand OR originalstatus<>1 OR sle<>0 OR physical<>0 OR itemcount<1 OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR ISNULL(LEN(legacysi),0) NOT BETWEEN 1 AND 10) BEGIN RAISERROR('Only submitted unapplied amount-only credit with original invoice link is supported.',16,1); RETURN; END;
 SELECT @cust=cust,@si=legacysi,@source=original,@amt=-grand,@dt=posting,@created=created,@ar=ar FROM #src;
 CREATE TABLE #gl(account nvarchar(140),debit decimal(28,9),credit decimal(28,9));
 SET @r=N'SELECT account,CAST(SUM(debit) AS DECIMAL(28,9)),CAST(SUM(credit) AS DECIMAL(28,9)) FROM '+@db+N'tabGL Entry'+NCHAR(96)+N' WHERE voucher_type=''Sales Invoice'' AND voucher_no='''+@CreditNote+''' AND is_cancelled=0 GROUP BY account';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #gl EXEC sp_executesql @q;
 CREATE TABLE #ple(typ varchar(140),doc varchar(140),amount decimal(28,9));
 SET @r=N'SELECT against_voucher_type,against_voucher_no,amount FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Sales Invoice'' AND voucher_no='''+@CreditNote+''' AND delinked=0';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #ple)<>1 OR NOT EXISTS(SELECT 1 FROM #ple WHERE typ='Sales Invoice' AND doc=@CreditNote AND amount=-@amt) OR (SELECT COUNT(*) FROM #gl WHERE account=@ar)<>1 OR NOT EXISTS(SELECT 1 FROM #gl WHERE account=@ar AND debit=0 AND credit=@amt) OR EXISTS(SELECT 1 FROM #gl g WHERE account<>@ar AND (debit<=0 OR credit<>0 OR debit<>ROUND(debit,2) OR (SELECT COUNT(*) FROM dbo.tEDIReceivableAccountMap m JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE m.SourceAccount=g.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM')<>1)) OR (SELECT SUM(debit) FROM #gl WHERE account<>@ar)<>@amt RAISERROR('GL/PLE or approved credit memo account mapping mismatch.',16,1);
 CREATE TABLE #detail(acct char(10) PRIMARY KEY,descr char(50),amt decimal(22,2));
 INSERT #detail SELECT m.LegacyAccount,c.cAcctName,SUM(g.debit) FROM #gl g JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=g.account COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='CM' JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE g.account<>@ar GROUP BY m.LegacyAccount,c.cAcctName;
 IF NOT EXISTS(SELECT 1 FROM #detail) OR (SELECT SUM(amt) FROM #detail)<>@amt RAISERROR('Credit memo detail mismatch.',16,1);
 BEGIN TRY
 BEGIN TRANSACTION;
 EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('Receipt lock unavailable.',16,1);
 IF (SELECT COUNT(*) FROM dbo.tSIHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@si AND cCustCode=@cust AND cstatus='ACTIVE')<>1 OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si) RAISERROR('Unique staged original invoice required.',16,1);
 SELECT @sm=cSMCode FROM dbo.tSIHed_EDI WHERE cSINo=@si;
 IF EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='Sales Invoice' AND SourceDocumentNo=@CreditNote AND (LegacyDocType<>'CM' OR SourceDetailKey<>'')) RAISERROR('Credit note already mapped to another document.',16,1);
 IF @Stage=0 BEGIN COMMIT; SELECT @CreditNote CreditNote,@si OriginalSI,@amt CreditAmount,@cust Customer,@sm Salesman,'PREVIEW' EDIAction; SELECT * FROM #detail; RETURN; END;
 CREATE TABLE #num(LegacyDocumentNo varchar(10),EDIAction varchar(20));
 INSERT #num EXEC dbo.sp_EDI_ReserveReceivableNumber @SourceCompany=N'QC Styropackaging Corporation',@SourceDocType='Sales Invoice',@SourceDocumentNo=@CreditNote,@LegacyDocType='CM',@Reserve=1;
 SELECT @cm=LegacyDocumentNo FROM #num;
 IF @cm IS NULL OR EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@cm) RAISERROR('Memo number collision.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tDMCMHed_EDI WHERE cMemoNo=@cm)
 BEGIN
 IF NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed_EDI WHERE cMemoNo=@cm AND cMemoType='CM' AND cCustCode=@cust AND cSMCode=@sm AND nTotalAmt=@amt AND nAmtPaid=0 AND ISNULL(nPDCamt,0)=0 AND cstatus='ACTIVE' AND dMemoDate=@dt) OR (SELECT COUNT(*) FROM dbo.tDMCMDet_EDI WHERE cMemoNo=@cm)<>(SELECT COUNT(*) FROM #detail) OR EXISTS(SELECT 1 FROM #detail x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDMCMDet_EDI d WHERE d.cMemoNo=@cm AND d.cAcctCode=x.acct AND d.cAcctName=x.descr AND d.nAmt=x.amt)) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2_EDI WHERE cMemoNo=@cm) OR EXISTS(SELECT 1 FROM dbo.tORDet2_EDI a JOIN dbo.tORHed_EDI h ON h.cORNo=a.cORNo AND h.cstatus='ACTIVE' WHERE a.cDocType='CM' AND a.cDocNo=@cm) RAISERROR('Existing staged memo differs or is applied.',16,1);
 COMMIT; SELECT @cm LegacyCM,'SKIP' EDIAction; RETURN;
 END;
 IF EXISTS(SELECT 1 FROM dbo.tDMCMDet_EDI WHERE cMemoNo=@cm) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2_EDI WHERE cMemoNo=@cm) RAISERROR('Orphan memo details.',16,1);
 INSERT dbo.tDMCMHed_EDI(cMemoNo,dMemoDate,cMemoType,cCustCode,cSMCode,cRemarks,cAcctCode,nTotalAmt,nAmtPaid,nPDCamt,cUserid,dentry,cstatus) VALUES(@cm,@dt,'CM',@cust,@sm,'ERP credit '+@CreditNote+' against '+@si,NULL,@amt,0,0,'EDI',@created,'ACTIVE');
 INSERT dbo.tDMCMDet_EDI(cMemoNo,cAcctCode,cAcctName,nAmt) SELECT @cm,acct,descr,amt FROM #detail;
 COMMIT; SELECT @cm LegacyCM,'INSERT' EDIAction;
 END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END
