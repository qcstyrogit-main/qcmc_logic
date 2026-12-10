CREATE PROCEDURE dbo.sp_EDI_PreviewPaymentAllocationShape @PaymentEntry varchar(140) AS
BEGIN
SET NOCOUNT ON;
IF DB_NAME()<>'ARIS' OR @PaymentEntry IS NULL OR @PaymentEntry NOT LIKE 'ACC-REC-%' OR @PaymentEntry LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid payment identity.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max);
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
CREATE TABLE #h(company varchar(140),party varchar(140),ds int,ptype varchar(30),mode varchar(140),paid decimal(28,9),allocated decimal(28,9),unallocated decimal(28,9),paidto varchar(140),bank varchar(140),hasPartyBank int,dt datetime,refdate datetime,intercompany int,receiptNo varchar(140));
SET @r=N'SELECT company,party,docstatus,payment_type,mode_of_payment,paid_amount,total_allocated_amount,unallocated_amount,paid_to,bank,IF(IFNULL(party_bank_account,'''')='''',0,1),posting_date,reference_date,IF(IFNULL(custom_intercompany_source_payment_entry,'''')<>'''' OR IFNULL(custom_intercompany_target_payment_entry,'''')<>'''',1,0),custom_ref_doc FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' WHERE name='''+@PaymentEntry+''' AND party_type=''Customer''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #h EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)<>1 OR EXISTS(SELECT 1 FROM #h WHERE ds<>1 OR company<>'QC Styropackaging Corporation' OR ptype<>'Receive') BEGIN RAISERROR('Submitted customer receipt for this company required.',16,1); RETURN; END;
CREATE TABLE #ref(line varchar(140),typ varchar(140),doc varchar(140),allocated decimal(28,9),outstanding decimal(28,9),legacy varchar(140),wh varchar(140),company varchar(140),party varchar(140),ds int,ret int,grand decimal(28,9));
SET @r=N'SELECT r.name,r.reference_doctype,r.reference_name,r.allocated_amount,r.outstanding_amount,s.custom_invoice_number,s.set_warehouse,s.company,s.customer,s.docstatus,s.is_return,s.grand_total FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent='''+@PaymentEntry+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ref EXEC sp_executesql @q;
CREATE TABLE #ple(line varchar(140),typ varchar(140),doc varchar(140),amount decimal(28,9),dt datetime,created datetime);
SET @r=N'SELECT name,against_voucher_type,against_voucher_no,amount,posting_date,creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' WHERE voucher_type=''Payment Entry'' AND voucher_no='''+@PaymentEntry+''' AND delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #ple EXEC sp_executesql @q;
SELECT r.typ,r.doc,MIN(r.legacy) LegacySI,MIN(r.wh) Warehouse,COUNT(*) SourceReferences,SUM(r.allocated) Allocated,MIN(r.outstanding) ReferenceOutstanding,MAX(r.grand) InvoiceGross,CASE WHEN MIN(r.company)=h.company AND MIN(r.party)=h.party AND MIN(r.ds)=1 AND MAX(r.ret)=0 AND MIN(r.legacy) IS NOT NULL AND LEN(MIN(r.legacy)) BETWEEN 1 AND 10 THEN 1 ELSE 0 END ValidInvoice
INTO #g FROM #ref r CROSS JOIN #h h GROUP BY r.typ,r.doc,h.company,h.party;
SELECT typ,doc,SUM(amount) PLEAmount,COUNT(*) LedgerRows INTO #p FROM #ple GROUP BY typ,doc;
SELECT COALESCE(g.typ,p.typ) ReferenceType,COALESCE(g.doc,p.doc) ReferenceDocument,g.LegacySI,g.Warehouse,g.SourceReferences,g.Allocated,g.ReferenceOutstanding,g.InvoiceGross,p.PLEAmount,p.LedgerRows,
CASE WHEN g.doc IS NULL AND p.typ='Payment Entry' AND p.doc=@PaymentEntry AND p.PLEAmount=-h.unallocated THEN 'UNAPPLIED_LEDGER_MATCH' WHEN g.doc IS NULL THEN 'UNMATCHED_LEDGER' WHEN g.ValidInvoice<>1 THEN 'REFERENCE_REVIEW' WHEN p.doc IS NULL OR p.PLEAmount<>-g.Allocated THEN 'LEDGER_MISMATCH' ELSE 'ALLOCATION_MATCH' END ReferenceStatus,
CASE WHEN EXISTS(SELECT 1 FROM dbo.tEDITransaction t WHERE t.IntegrationName='SalesInvoice_QC_LIVE' AND t.DocumentNo=g.doc COLLATE DATABASE_DEFAULT AND t.Status='Synced' AND t.LastAction IN ('INSERT','UPDATE') AND LEFT(t.SyncedSnapshot,CHARINDEX('|',t.SyncedSnapshot+'|')-1)=g.LegacySI COLLATE DATABASE_DEFAULT) THEN 1 ELSE 0 END TrackedSI
INTO #result FROM #g g FULL OUTER JOIN #p p ON g.typ=p.typ AND g.doc=p.doc CROSS JOIN #h h;
SELECT @PaymentEntry PaymentEntry,h.mode,h.paid,h.allocated,h.unallocated,h.paidto,h.bank SourceBankField,h.hasPartyBank,h.dt,h.refdate,h.intercompany,(SELECT COUNT(*) FROM #ref) ReferenceRows,(SELECT COUNT(*) FROM #g) ReferenceGroups,(SELECT SUM(Allocated) FROM #g) SumReferences,(SELECT SUM(PLEAmount) FROM #p) SumLedger,
CASE WHEN h.intercompany=1 THEN 'DEFERRED_INTERCOMPANY' WHEN h.unallocated<0 OR ISNULL((SELECT SUM(Allocated) FROM #g),0)<>h.allocated OR EXISTS(SELECT 1 FROM #result WHERE ReferenceStatus NOT IN ('ALLOCATION_MATCH','UNAPPLIED_LEDGER_MATCH')) OR ISNULL((SELECT SUM(PLEAmount) FROM #p WHERE typ='Payment Entry' AND doc=@PaymentEntry),0)<>-h.unallocated THEN 'ALLOCATION_REVIEW' WHEN h.unallocated>0 AND NOT EXISTS(SELECT 1 FROM #g) THEN 'UNAPPLIED_SHAPE' WHEN h.unallocated>0 THEN 'PARTIALLY_APPLIED_SHAPE' WHEN (SELECT COUNT(*) FROM #g)>1 THEN 'MULTI_INVOICE_SHAPE' ELSE 'SINGLE_INVOICE_SHAPE' END EDIAction
FROM #h h;
SELECT * FROM #result ORDER BY ReferenceType,ReferenceDocument;
SELECT 'READ_ONLY_REFERENCE_EVIDENCE' EDIAction,0 Posted;
END