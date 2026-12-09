CREATE PROCEDURE dbo.sp_EDI_PreviewChequeInstrument @PaymentEntry varchar(140), @AsOfDate datetime=NULL AS
BEGIN
SET NOCOUNT ON;
IF @PaymentEntry IS NULL OR @PaymentEntry LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid payment identity',16,1); RETURN; END;
IF @AsOfDate IS NULL SET @AsOfDate=GETDATE();
SET @AsOfDate=DATEADD(day,DATEDIFF(day,0,@AsOfDate),0);
CREATE TABLE #p(doc varchar(140),company nvarchar(140),posting datetime,checkdate datetime,checkno nvarchar(140),issuingbank nvarchar(140),partybank nvarchar(140),receivingaccount nvarchar(140),amount decimal(28,9),allocated decimal(28,9),status int,mode nvarchar(140),paymenttype nvarchar(140),partytype nvarchar(140),bankparty nvarchar(140),paymentparty nvarchar(140),bankpartytype nvarchar(140));
DECLARE @r nvarchar(max),@q nvarchar(max);
SET @r=N'SELECT p.name,p.company,p.posting_date,p.reference_date,p.reference_no,b.bank,p.party_bank_account,p.paid_to,p.received_amount,p.total_allocated_amount,p.docstatus,p.mode_of_payment,p.payment_type,p.party_type,b.party,p.party,b.party_type FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Entry'+NCHAR(96)+N' p LEFT JOIN '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabBank Account'+NCHAR(96)+N' b ON b.name=p.party_bank_account WHERE p.name='''+@PaymentEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+''')';
INSERT #p EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #p)<>1 BEGIN RAISERROR('Payment not found or ambiguous',16,1); RETURN; END;
SELECT p.doc,p.company,p.posting,p.checkdate,p.checkno,p.issuingbank,p.partybank,p.receivingaccount,p.amount,p.allocated,CASE WHEN ISNULL(p.partybank,'')='' THEN '' ELSE m.LegacyBankCode END,
CASE WHEN p.status<>1 OR p.mode<>'Cheque' OR p.paymenttype<>'Receive' OR p.partytype<>'Customer' OR p.company<>N'QC Styropackaging Corporation' THEN NULL WHEN p.checkdate IS NULL OR p.posting IS NULL OR p.posting>@AsOfDate THEN NULL WHEN p.checkdate<=p.posting THEN 'C' WHEN p.checkdate<=@AsOfDate THEN 'G' ELSE 'D' END AS ProposedClassification,
CASE WHEN p.checkdate<=p.posting AND p.posting<=@AsOfDate THEN p.posting WHEN p.checkdate<=@AsOfDate AND p.posting<=@AsOfDate THEN p.checkdate ELSE NULL END AS ProposedClearedDate,
CASE WHEN p.status<>1 OR p.mode<>'Cheque' OR p.paymenttype<>'Receive' OR p.partytype<>'Customer' OR p.company<>N'QC Styropackaging Corporation' THEN 'INVALID_SOURCE' WHEN p.checkdate IS NULL OR p.posting IS NULL OR p.posting>@AsOfDate OR ISNULL(LEN(LTRIM(RTRIM(p.checkno))),0) NOT BETWEEN 1 AND 15 OR p.amount IS NULL OR p.amount<=0 OR p.amount<>ROUND(p.amount,2) OR p.amount<>p.allocated THEN 'INVALID_INSTRUMENT' WHEN ISNULL(p.partybank,'')='' THEN 'PREVIEW_VALID' WHEN ISNULL(p.bankparty,'')<>p.paymentparty OR ISNULL(p.bankpartytype,'')<>'Customer' THEN 'INVALID_ISSUING_BANK' WHEN m.SourceBank IS NULL THEN 'UNMAPPED_BANK' ELSE 'PREVIEW_VALID' END AS Validation
FROM #p p LEFT JOIN dbo.tEDIReceivableBankMap m ON m.SourceBank=p.issuingbank COLLATE DATABASE_DEFAULT AND m.Enabled=1;
END