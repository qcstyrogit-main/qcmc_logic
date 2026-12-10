CREATE PROCEDURE dbo.sp_EDI_PreviewORApplicationDelta @PaymentEntry varchar(140) AS
BEGIN
SET NOCOUNT ON;
IF DB_NAME()<>'ARIS' OR @PaymentEntry IS NULL OR @PaymentEntry NOT LIKE 'ACC-REC-%' OR @PaymentEntry LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid receipt identity.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@orno varchar(10),@instrument varchar(15),@maps int;
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
CREATE TABLE #h(company varchar(140),party varchar(140),ds int,ptype varchar(30),allocated decimal(28,9),unallocated decimal(28,9),intercompany int);
SET @r=N'SELECT company,party,docstatus,payment_type,total_allocated_amount,unallocated_amount,IF(IFNULL(custom_intercompany_source_payment_entry,'''')<>'''' OR IFNULL(custom_intercompany_target_payment_entry,'''')<>'''',1,0) FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' WHERE name='''+@PaymentEntry+''' AND party_type=''Customer''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #h EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)<>1 OR EXISTS(SELECT 1 FROM #h WHERE company<>'QC Styropackaging Corporation' OR ds<>1 OR ptype<>'Receive' OR intercompany<>0) BEGIN RAISERROR('Submitted non-intercompany receipt required.',16,1); RETURN; END;
SELECT @maps=COUNT(*),@orno=MAX(LegacyDocumentNo) FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany='QC Styropackaging Corporation' AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@PaymentEntry AND SourceDetailKey='' AND LegacyDocType='OR';
CREATE TABLE #ref(line varchar(140),typ varchar(140),doc varchar(140),amt decimal(28,9),legacy varchar(140),company varchar(140),party varchar(140),ds int,ret int);
SET @r=N'SELECT r.name,r.reference_doctype,r.reference_name,r.allocated_amount,s.custom_invoice_number,s.company,s.customer,s.docstatus,s.is_return FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent='''+@PaymentEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ref EXEC sp_executesql @q;
CREATE TABLE #ple(typ varchar(140),doc varchar(140),amt decimal(28,9));
SET @r=N'SELECT against_voucher_type,against_voucher_no,amount FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Payment Entry'' AND voucher_no='''+@PaymentEntry+''' AND delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #ref r CROSS JOIN #h h WHERE r.typ<>'Sales Invoice' OR ISNULL(r.ret,1)<>0 OR ISNULL(r.ds,0)<>1 OR ISNULL(r.company,'')<>h.company OR ISNULL(r.party,'')<>h.party OR ISNULL(LEN(r.legacy),0) NOT BETWEEN 1 AND 10 OR r.amt<=0 OR r.amt<>ROUND(r.amt,2)) BEGIN SELECT 'SOURCE_REFERENCE_REVIEW' EDIAction; RETURN; END;
SELECT doc,MIN(legacy) legacy,SUM(amt) amt INTO #wanted FROM #ref GROUP BY doc;
IF EXISTS(SELECT legacy FROM #wanted GROUP BY legacy HAVING COUNT(*)>1) OR EXISTS(SELECT 1 FROM #wanted w WHERE w.amt<>-ISNULL((SELECT SUM(p.amt) FROM #ple p WHERE p.typ='Sales Invoice' AND p.doc=w.doc),0)) OR EXISTS(SELECT 1 FROM #ple p WHERE NOT EXISTS(SELECT 1 FROM #wanted w WHERE p.typ='Sales Invoice' AND p.doc=w.doc) AND NOT(p.typ='Payment Entry' AND p.doc=@PaymentEntry)) OR EXISTS(SELECT 1 FROM #h h WHERE h.allocated<>ISNULL((SELECT SUM(amt) FROM #wanted),0) OR h.unallocated<0 OR h.unallocated<>-ISNULL((SELECT SUM(amt) FROM #ple WHERE typ='Payment Entry' AND doc=@PaymentEntry),0)) BEGIN SELECT 'LEDGER_REVIEW' EDIAction; RETURN; END;
IF @maps<>1 BEGIN SELECT CASE WHEN @maps=0 THEN 'NEW_OR_MAPPING_REQUIRED' ELSE 'AMBIGUOUS_OR_MAPPING' END EDIAction,@orno LegacyOR; SELECT * FROM #wanted ORDER BY doc; RETURN; END;
IF (SELECT COUNT(*) FROM dbo.tORHed WHERE cORNo=@orno AND cstatus='ACTIVE')<>1 OR (SELECT COUNT(*) FROM dbo.tORDet WHERE cORNo=@orno)<>1 BEGIN SELECT 'HEADER_OR_INSTRUMENT_REVIEW' EDIAction; RETURN; END;
SELECT @instrument=cCheckNo FROM dbo.tORDet WHERE cORNo=@orno;
IF EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@orno AND (cCheckNo<>@instrument OR cDocType<>'SI' OR ISNULL(nevat,0)<>0)) BEGIN SELECT 'SPECIAL_APPLICATION_REVIEW' EDIAction; RETURN; END;
SELECT RTRIM(cDocNo) legacy,nAmtApplied amt INTO #actual FROM dbo.tORDet2 WHERE cORNo=@orno AND cCheckNo=@instrument AND cDocType='SI';
SELECT @orno LegacyOR,@instrument Instrument,COALESCE(w.legacy,a.legacy) LegacySI,w.doc SourceInvoice,a.amt ExistingAmount,w.amt DesiredAmount,CASE WHEN a.legacy IS NULL THEN 'INSERT_CANDIDATE' WHEN w.legacy IS NULL THEN 'UNAPPLY_CANDIDATE' WHEN a.amt<>w.amt THEN 'UPDATE_CANDIDATE' ELSE 'SKIP_CANDIDATE' END ProposedAction FROM #wanted w FULL OUTER JOIN #actual a ON w.legacy COLLATE DATABASE_DEFAULT=a.legacy COLLATE DATABASE_DEFAULT ORDER BY LegacySI;
SELECT 'READ_ONLY_DELTA_REQUIRES_PRIOR_SNAPSHOT_AND_TARGET_VALIDATION' EDIAction,0 Posted;
END