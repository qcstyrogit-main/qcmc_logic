CREATE PROCEDURE dbo.sp_EDI_DebitMemoPilot @JournalEntry varchar(140), @Stage bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF DB_NAME()<>'ARIS' OR @JournalEntry IS NULL OR @JournalEntry NOT LIKE 'ACC-JV-%' OR @JournalEntry LIKE '%[^A-Za-z0-9-]%' OR @Stage IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid debit memo pilot identity.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@cust char(5),@sm char(2),@dm varchar(10),@amt decimal(22,2),@dt datetime,@created datetime,@ar nvarchar(140),@party varchar(140),@lock int,@err nvarchar(2048);
SET @db=NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96);
CREATE TABLE #src(company nvarchar(140),ds int,vtype varchar(140),opening varchar(20),multi int,totaldebit decimal(28,9),totalcredit decimal(28,9),dt datetime,created datetime,acct nvarchar(140),atype varchar(140),acctcompany nvarchar(140),currency varchar(10),partytype varchar(140),party varchar(140),cust varchar(140),debit decimal(28,9),credit decimal(28,9),exrate decimal(28,9),reftype varchar(140),refname varchar(140));
SET @r=N'SELECT j.company,j.docstatus,j.voucher_type,j.is_opening,j.multi_currency,j.total_debit,j.total_credit,j.posting_date,j.creation,a.account,k.account_type,k.company,k.account_currency,a.party_type,a.party,c.custom_legacy_qc_code,a.debit,a.credit,a.exchange_rate,a.reference_type,a.reference_name FROM '+@db+N'tabJournal Entry'+NCHAR(96)+N' j JOIN '+@db+N'tabJournal Entry Account'+NCHAR(96)+N' a ON a.parent=j.name JOIN '+@db+N'tabAccount'+NCHAR(96)+N' k ON k.name=a.account LEFT JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=a.party AND a.party_type=''Customer'' WHERE j.name='''+@JournalEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #src EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #src)<2 OR EXISTS(SELECT 1 FROM #src WHERE company<>N'QC Styropackaging Corporation' OR acctcompany<>company OR ds<>1 OR vtype<>'Debit Note' OR ISNULL(opening,'No')<>'No' OR multi<>0 OR currency<>'PHP' OR exrate<>1 OR totaldebit<=0 OR totaldebit<>totalcredit OR debit<0 OR credit<0 OR debit<>ROUND(debit,2) OR credit<>ROUND(credit,2) OR ISNULL(reftype,'')<>'' OR ISNULL(refname,'')<>'' OR (debit>0 AND credit>0)) OR (SELECT COUNT(*) FROM #src WHERE debit>0)<>1 BEGIN RAISERROR('Only submitted standalone single-customer PHP Debit Note journals supported.',16,1); RETURN; END;
IF NOT EXISTS(SELECT 1 FROM #src WHERE debit>0 AND atype='Receivable' AND partytype='Customer' AND ISNULL(LEN(cust),0) BETWEEN 1 AND 5 AND debit=totaldebit) OR EXISTS(SELECT 1 FROM #src WHERE debit=0 AND (credit<=0 OR ISNULL(partytype,'')<>'' OR ISNULL(party,'')<>'' OR (SELECT COUNT(*) FROM dbo.tEDIReceivableAccountMap m JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE m.SourceAccount=#src.acct COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='DM')<>1)) BEGIN RAISERROR('Customer or approved DM account mapping invalid.',16,1); RETURN; END;
SELECT @cust=cust,@party=party,@ar=acct,@amt=debit,@dt=dt,@created=created FROM #src WHERE debit>0;
IF (SELECT SUM(credit) FROM #src)<>@amt BEGIN RAISERROR('Journal total mismatch.',16,1); RETURN; END;
CREATE TABLE #gl(acct nvarchar(140),debit decimal(28,9),credit decimal(28,9));
SET @r=N'SELECT account,CAST(SUM(debit) AS DECIMAL(28,9)),CAST(SUM(credit) AS DECIMAL(28,9)) FROM '+@db+N'tabGL Entry'+NCHAR(96)+N' WHERE voucher_type=''Journal Entry'' AND voucher_no='''+@JournalEntry+''' AND is_cancelled=0 GROUP BY account';
SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #gl EXEC sp_executesql @q;
CREATE TABLE #ple(typ varchar(140),doc varchar(140),party varchar(140),acct nvarchar(140),amount decimal(28,9));
SET @r=N'SELECT against_voucher_type,against_voucher_no,party,account,amount FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Journal Entry'' AND voucher_no='''+@JournalEntry+''' AND delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #ple)<>1 OR NOT EXISTS(SELECT 1 FROM #ple WHERE typ='Journal Entry' AND doc=@JournalEntry AND party=@party AND acct=@ar AND amount=@amt) OR EXISTS(SELECT acct,SUM(debit),SUM(credit) FROM #src GROUP BY acct EXCEPT SELECT acct,debit,credit FROM #gl) OR EXISTS(SELECT acct,debit,credit FROM #gl EXCEPT SELECT acct,SUM(debit),SUM(credit) FROM #src GROUP BY acct) BEGIN RAISERROR('GL or unapplied receivable evidence mismatch.',16,1); RETURN; END;
IF (SELECT COUNT(*) FROM dbo.MCustomer WHERE cCustCode=@cust)<>1 BEGIN RAISERROR('Ambiguous legacy customer.',16,1); RETURN; END;
SELECT @sm=cSMcode FROM dbo.MCustomer WHERE cCustCode=@cust;
IF NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMcode=@sm) BEGIN RAISERROR('Salesman mapping missing.',16,1); RETURN; END;
CREATE TABLE #detail(acct char(10) PRIMARY KEY,descr char(50),amt decimal(22,2));
INSERT #detail SELECT m.LegacyAccount,c.cAcctName,SUM(s.credit) FROM #src s JOIN dbo.tEDIReceivableAccountMap m ON m.SourceAccount=s.acct COLLATE DATABASE_DEFAULT AND m.Enabled=1 AND m.Treatment='DM' JOIN dbo.mCOA c ON c.cAcctCode=m.LegacyAccount WHERE s.credit>0 GROUP BY m.LegacyAccount,c.cAcctName;
IF NOT EXISTS(SELECT 1 FROM #detail) OR (SELECT SUM(amt) FROM #detail)<>@amt BEGIN RAISERROR('Debit memo detail mismatch.',16,1); RETURN; END;
IF @Stage=0 BEGIN SELECT @JournalEntry SourceJournal,@cust Customer,@sm Salesman,@amt DebitAmount,'PREVIEW' EDIAction; SELECT * FROM #detail; RETURN; END;
BEGIN TRY
BEGIN TRANSACTION;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Receipt lock unavailable.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='Journal Entry' AND SourceDocumentNo=@JournalEntry AND (LegacyDocType<>'DM' OR SourceDetailKey<>'')) RAISERROR('Journal already mapped differently.',16,1);
CREATE TABLE #num(LegacyDocumentNo varchar(10),EDIAction varchar(20));
INSERT #num EXEC dbo.sp_EDI_ReserveReceivableNumber @SourceCompany=N'QC Styropackaging Corporation',@SourceDocType='Journal Entry',@SourceDocumentNo=@JournalEntry,@LegacyDocType='DM',@Reserve=1;
SELECT @dm=LegacyDocumentNo FROM #num;
IF @dm IS NULL OR EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@dm) RAISERROR('Memo number collision.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tDMCMHed_EDI WHERE cMemoNo=@dm)
BEGIN
IF NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed_EDI WHERE cMemoNo=@dm AND cMemoType='DM' AND cCustCode=@cust AND cSMCode=@sm AND nTotalAmt=@amt AND nAmtPaid=0 AND ISNULL(nPDCamt,0)=0 AND cstatus='ACTIVE' AND dMemoDate=@dt) OR (SELECT COUNT(*) FROM dbo.tDMCMDet_EDI WHERE cMemoNo=@dm)<>(SELECT COUNT(*) FROM #detail) OR EXISTS(SELECT 1 FROM #detail x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDMCMDet_EDI d WHERE d.cMemoNo=@dm AND d.cAcctCode=x.acct AND d.nAmt=x.amt)) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2_EDI WHERE cMemoNo=@dm) OR EXISTS(SELECT 1 FROM dbo.tORDet2_EDI a JOIN dbo.tORHed_EDI h ON h.cORNo=a.cORNo AND h.cstatus='ACTIVE' WHERE a.cDocType='DM' AND a.cDocNo=@dm) RAISERROR('Existing debit memo differs or has applications.',16,1);
COMMIT; SELECT @dm LegacyDM,'SKIP' EDIAction; RETURN;
END;
IF EXISTS(SELECT 1 FROM dbo.tDMCMDet_EDI WHERE cMemoNo=@dm) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2_EDI WHERE cMemoNo=@dm) RAISERROR('Orphan memo details.',16,1);
INSERT dbo.tDMCMHed_EDI(cMemoNo,dMemoDate,cMemoType,cCustCode,cSMCode,cRemarks,cAcctCode,nTotalAmt,nAmtPaid,nPDCamt,cUserid,dentry,cstatus) VALUES(@dm,@dt,'DM',@cust,@sm,'ERP debit '+@JournalEntry,NULL,@amt,0,0,'EDI',@created,'ACTIVE');
INSERT dbo.tDMCMDet_EDI(cMemoNo,cAcctCode,cAcctName,nAmt) SELECT @dm,acct,descr,amt FROM #detail;
COMMIT; SELECT @dm LegacyDM,'INSERT' EDIAction;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END
