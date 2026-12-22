CREATE PROCEDURE dbo.sp_EDI_EG_StageCollectionReceipt_Test
 @CollectionReceipt varchar(140), @Stage bit=0
AS
BEGIN
 SET NOCOUNT ON; SET XACT_ABORT ON;
 IF DB_NAME()<>'ARIS' OR @CollectionReceipt IS NULL OR @CollectionReceipt NOT LIKE 'CR-%'
    OR @CollectionReceipt LIKE '%[^A-Za-z0-9-]%' OR @Stage NOT IN (0,1)
 BEGIN RAISERROR('Invalid test writer context or Collection Receipt identity.',16,1); RETURN; END;
 DECLARE @r nvarchar(max),@q nvarchar(max),@orno varchar(10),@company varchar(140),
 @customer varchar(140),@cust varchar(5),@sm varchar(2),@sourcewh varchar(140),@receipt_no varchar(140),
 @wh varchar(5),@posting datetime,@received decimal(22,2),@allocated decimal(22,2),
 @deductions decimal(22,2),@taxes decimal(22,2),@owned int,@err nvarchar(2048);
 CREATE TABLE #h(company varchar(140),customer varchar(140),posting datetime,ds int,
 received decimal(22,2),allocated decimal(22,2),deductions decimal(22,2),taxes decimal(22,2),
 modified datetime,legacy_customer varchar(140),receipt_no varchar(140));
 SET @r=N'SELECT cr.company,cr.customer,cr.posting_date,cr.docstatus,cr.total_received,cr.total_allocated,
 cr.total_deductions,cr.total_taxes,cr.modified,c.custom_legacy_qc_code,cr.receipt_no
 FROM . cr JOIN . c ON c.name=cr.customer
 WHERE cr.name='''+@CollectionReceipt+N'''';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')';
 INSERT #h EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #h)<>1 BEGIN SELECT 'SOURCE_PARENT_REVIEW' EDIAction; RETURN; END;
 SELECT @company=company,@customer=customer,@posting=posting,@received=received,@allocated=allocated,
 @deductions=deductions,@taxes=taxes,@cust=legacy_customer,@receipt_no=receipt_no
 FROM #h WHERE ds=1 AND company='QC Styropackaging Corporation';
 IF @company IS NULL OR ISNULL(LEN(@cust),0) NOT BETWEEN 1 AND 5 OR @posting IS NULL
 BEGIN SELECT 'PARENT_COMPANY_CUSTOMER_OR_STATUS_REVIEW' EDIAction; RETURN; END;
 IF ISNULL(@deductions,0)<>0 OR ISNULL(@taxes,0)<>0
 BEGIN SELECT 'COLLECTION_TAX_OR_DEDUCTION_REVIEW' EDIAction,@CollectionReceipt SourceCollection; RETURN; END;
 CREATE TABLE #i(idx int,instrument_key varchar(140),mode varchar(140),bank varchar(140),
 checkno varchar(140),checkdate datetime,paid decimal(22,2),applied decimal(22,2),
 unallocated decimal(22,2),pe varchar(140),pe_status int,pe_company varchar(140),pe_party varchar(140),
 pe_type varchar(30),pe_party_type varchar(30),pe_mode varchar(140),pe_paid decimal(22,2),
 pe_received decimal(22,2),pe_allocated decimal(22,2),pe_unallocated decimal(22,2),
 pe_taxes decimal(22,2),ded_count int,tax_count int,charge_count int,pe_modified datetime,
 pe_posting datetime,pe_collection varchar(140),pe_instrument varchar(140),paid_to varchar(140),pe_ref_doc varchar(140));
 SET @r=N'SELECT i.idx,i.instrument_key,i.mode_of_payment,i.bank,i.reference_no,i.reference_date,
 i.paid_amount,i.applied_amount,i.unallocated_amount,i.payment_entry,p.docstatus,p.company,p.party,
 p.payment_type,p.party_type,p.mode_of_payment,p.paid_amount,p.received_amount,p.total_allocated_amount,
 p.unallocated_amount,p.total_taxes_and_charges,
 (SELECT COUNT(*) FROM . d WHERE d.parent=p.name),
 (SELECT COUNT(*) FROM . t WHERE t.parent=p.name),
 (SELECT COUNT(*) FROM . ch WHERE ch.parent=i.parent AND ch.instrument_key=i.instrument_key),
 p.modified,p.posting_date,p.custom_collection_receipt,p.custom_collection_instrument_key,p.paid_to,p.custom_ref_doc
 FROM . i
 LEFT JOIN . p ON p.name=i.payment_entry
 WHERE i.parent='''+@CollectionReceipt+N''' ORDER BY i.idx';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')';
 INSERT #i EXEC sp_executesql @q;
 IF NOT EXISTS(SELECT 1 FROM #i) OR EXISTS(SELECT 1 FROM #i WHERE
 ISNULL(instrument_key,'')='' OR ISNULL(pe,'')='' OR pe_status<>1 OR pe_company<>'QC Styropackaging Corporation'
 OR pe_party<>@customer OR pe_type<>'Receive' OR pe_party_type<>'Customer'
 OR ISNULL(pe_mode,'')<>ISNULL(mode,'') OR paid<=0 OR paid<>ROUND(paid,2)
 OR pe_paid<>paid OR pe_received<>paid OR pe_allocated<>applied OR pe_unallocated<>unallocated
 OR ISNULL(pe_taxes,0)<>0 OR ded_count<>0 OR tax_count<>0 OR charge_count<>0
 OR pe_collection<>@CollectionReceipt OR pe_instrument<>instrument_key OR ISNULL(pe_ref_doc,'')<>ISNULL(@receipt_no,'') OR pe_posting<>@posting)
 BEGIN SELECT 'INSTRUMENT_OR_CHILD_PAYMENT_ENTRY_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT instrument_key FROM #i GROUP BY instrument_key HAVING COUNT(*)<>1)
 OR EXISTS(SELECT pe FROM #i GROUP BY pe HAVING COUNT(*)<>1)
 BEGIN SELECT 'INSTRUMENT_OWNERSHIP_REVIEW' EDIAction; RETURN; END;
 CREATE TABLE #owned(n int);
 SET @r=N'SELECT COUNT(*) FROM . WHERE custom_collection_receipt='''+@CollectionReceipt+N'''';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')';
 INSERT #owned EXEC sp_executesql @q; SELECT @owned=n FROM #owned;
 IF ISNULL(@owned,0)<>(SELECT COUNT(*) FROM #i)
 BEGIN SELECT 'ORPHAN_OR_DUPLICATE_CHILD_PAYMENT_ENTRY_REVIEW' EDIAction; RETURN; END;
 CREATE TABLE #a(pe varchar(140),instrument_key varchar(140),line int,typ varchar(140),doc varchar(140),
 amount decimal(22,2),legacy varchar(140),si_company varchar(140),si_customer varchar(140),
 si_status int,is_return int,si_date datetime,gross decimal(22,2),si_customer_code varchar(140),warehouse varchar(140));
 SET @r=N'SELECT r.parent,i.instrument_key,r.idx,r.reference_doctype,r.reference_name,r.allocated_amount,
 s.custom_invoice_number,s.company,s.customer,s.docstatus,s.is_return,s.posting_date,s.grand_total,
 c.custom_legacy_qc_code,s.set_warehouse
 FROM . r
 JOIN . i ON i.payment_entry=r.parent AND i.parent='''+@CollectionReceipt+N'''
 LEFT JOIN . s ON s.name=r.reference_name AND r.reference_doctype=''Sales Invoice''
 LEFT JOIN . c ON c.name=s.customer
 WHERE r.parent IN (SELECT payment_entry FROM . WHERE parent='''+@CollectionReceipt+N''')';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')';
 INSERT #a EXEC sp_executesql @q;
 IF EXISTS(SELECT 1 FROM #a WHERE typ<>'Sales Invoice' OR ISNULL(LEN(legacy),0) NOT BETWEEN 1 AND 10
 OR si_company<>'QC Styropackaging Corporation' OR si_customer<>@customer OR si_status<>1 OR is_return<>0
 OR amount IS NULL OR amount<=0 OR amount<>ROUND(amount,2)
 OR ISNULL(si_customer_code,'')<>@cust OR ISNULL(warehouse,'')='')
 BEGIN SELECT 'INVOICE_REFERENCE_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #i i WHERE i.applied<>ISNULL((SELECT SUM(a.amount) FROM #a a WHERE a.pe=i.pe),0))
 BEGIN SELECT 'INSTRUMENT_ALLOCATION_MISMATCH' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #a GROUP BY pe,doc HAVING COUNT(*)>1)
 OR EXISTS(SELECT CASE WHEN mode='Cash' THEN 'CASH' ELSE checkno END FROM #i
   GROUP BY CASE WHEN mode='Cash' THEN 'CASH' ELSE checkno END HAVING COUNT(*)>1)
 BEGIN SELECT 'DUPLICATE_TENDER_OR_INVOICE_REFERENCE_REVIEW' EDIAction; RETURN; END;
 IF (SELECT SUM(paid) FROM #i)<>@received OR (SELECT SUM(amount) FROM #a)<>@allocated
 BEGIN SELECT 'PARENT_AMOUNT_CONSERVATION_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #i WHERE mode NOT IN ('Cash','Cheque'))
 BEGIN SELECT 'UNSUPPORTED_INSTRUMENT_MODE_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #i WHERE mode='Cheque' AND
 (ISNULL(LEN(LTRIM(RTRIM(checkno))),0) NOT BETWEEN 1 AND 15 OR checkdate IS NULL OR ISNULL(bank,'')=''))
 BEGIN SELECT 'CHEQUE_INSTRUMENT_REVIEW' EDIAction; RETURN; END;
 CREATE TABLE #crref(instrument_key varchar(140),typ varchar(140),doc varchar(140),amount decimal(22,2),
 cwt decimal(22,2),taxdetails varchar(max));
 SET @r=N'SELECT instrument_key,reference_doctype,reference_name,allocated_amount,invoice_cwt,invoice_tax_details
 FROM . WHERE parent='''+@CollectionReceipt+N'''';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')';
 INSERT #crref EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #crref)<>(SELECT COUNT(*) FROM #a)
 OR EXISTS(SELECT 1 FROM #crref c WHERE ISNULL(c.cwt,0)<>0 OR ISNULL(c.taxdetails,'')<>''
 OR NOT EXISTS(SELECT 1 FROM #a a WHERE a.instrument_key=c.instrument_key AND a.typ=c.typ AND a.doc=c.doc AND a.amount=c.amount))
 OR EXISTS(SELECT 1 FROM #a a WHERE NOT EXISTS(SELECT 1 FROM #crref c
   WHERE c.instrument_key=a.instrument_key AND c.typ=a.typ AND c.doc=a.doc AND c.amount=a.amount))
 BEGIN SELECT 'COLLECTION_REFERENCE_OR_CWT_REVIEW' EDIAction; RETURN; END;
 CREATE TABLE #ple(pe varchar(140),typ varchar(140),doc varchar(140),amount decimal(22,2));
 SET @r=N'SELECT p.voucher_no,p.against_voucher_type,p.against_voucher_no,p.amount
 FROM . p
 WHERE p.voucher_type=''Payment Entry'' AND p.delinked=0
 AND p.voucher_no IN (SELECT payment_entry FROM . WHERE parent='''+@CollectionReceipt+N''')';
 SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+N''')';
 INSERT #ple EXEC sp_executesql @q;
 IF EXISTS(SELECT 1 FROM #a a WHERE -ISNULL((SELECT SUM(p.amount) FROM #ple p
   WHERE p.pe=a.pe AND p.typ=a.typ AND p.doc=a.doc),0)<>a.amount)
 OR EXISTS(SELECT 1 FROM #ple p WHERE p.typ<>'Payment Entry' AND NOT EXISTS
   (SELECT 1 FROM #a a WHERE a.pe=p.pe AND a.typ=p.typ AND a.doc=p.doc))
 BEGIN SELECT 'PAYMENT_LEDGER_REVIEW' EDIAction; RETURN; END;
 IF (SELECT COUNT(DISTINCT warehouse) FROM #a)<>1
 BEGIN SELECT 'MIXED_WAREHOUSE_REVIEW' EDIAction; RETURN; END;
 SELECT @sourcewh=MIN(warehouse) FROM #a;
 SELECT @sm=cSMCode FROM dbo.MCustomer WHERE cCustCode=@cust;
 IF (SELECT COUNT(*) FROM dbo.MCustomer WHERE cCustCode=@cust)<>1
 OR NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMCode=@sm)
 BEGIN SELECT 'LEGACY_CUSTOMER_OR_SALESMAN_MAPPING_REVIEW' EDIAction; RETURN; END;
 EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@sourcewh,@LegacyWarehouse=@wh OUTPUT,@LegacyCustomer=@cust;
 IF @wh IS NULL BEGIN SELECT 'LEGACY_WAREHOUSE_MAPPING_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #i i WHERE i.mode='Cash' AND NOT EXISTS
   (SELECT 1 FROM dbo.tEDIReceivableAccountMap m WHERE m.SourceAccount=i.paid_to COLLATE DATABASE_DEFAULT
    AND m.Enabled=1 AND m.Treatment='CASH'))
 BEGIN SELECT 'CASH_ACCOUNT_MAPPING_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #i i WHERE i.mode='Cheque' AND NOT EXISTS
   (SELECT 1 FROM dbo.tEDIReceivableBankMap b WHERE b.SourceBank=i.bank COLLATE DATABASE_DEFAULT AND b.Enabled=1))
 BEGIN SELECT 'CHEQUE_BANK_MAPPING_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #a a WHERE (SELECT COUNT(*) FROM dbo.tSIHed_EDI h
   WHERE h.cSINo=a.legacy COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE'
   AND h.cSItype='CH' AND h.cWHCode=@wh AND h.dSIDate=a.si_date AND h.nSIAmt=a.gross
   AND ISNULL(h.isFOB,0)=0)<>1)
 BEGIN SELECT 'LEGACY_INVOICE_IDENTITY_REVIEW' EDIAction; RETURN; END;
 IF EXISTS(SELECT 1 FROM #a a GROUP BY a.legacy HAVING SUM(a.amount)>
   (SELECT MIN(h.nSIAmt-h.nPaidAmt-h.nPDCamt-h.nEVAT) FROM dbo.tSIHed_EDI h
    WHERE h.cSINo=a.legacy COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE'))
 BEGIN SELECT 'LEGACY_INVOICE_BALANCE_REVIEW' EDIAction; RETURN; END;
 SET @orno='T'+RIGHT('000000000'+CONVERT(varchar(9),ABS(CONVERT(bigint,CHECKSUM(@CollectionReceipt)))),9);
 IF EXISTS(SELECT 1 FROM dbo.tORHed_EDI WHERE cORNo=@orno)
 BEGIN SELECT 'TEST_OR_COLLISION' EDIAction,@orno ProposedTestOR; RETURN; END;
 SELECT 'TEST_PREVIEW' EDIAction,@CollectionReceipt SourceCollection,@orno ProposedTestOR,
 @company Company,@cust LegacyCustomer,@sm LegacySalesman,@wh LegacyWarehouse,
 @posting ORDate,@received TotalReceived,@allocated TotalAllocated,
 (SELECT COUNT(*) FROM #i) InstrumentCount,(SELECT COUNT(*) FROM #a) ApplicationCount;
 SELECT i.instrument_key InstrumentKey,i.pe PaymentEntry,i.mode Mode,
 CASE WHEN i.mode='Cash' THEN 'CASH' ELSE i.checkno END LegacyCheckNo,
 CASE WHEN i.mode='Cash' THEN 'CASH' ELSE ISNULL((SELECT MAX(b.LegacyBankCode)
   FROM dbo.tEDIReceivableBankMap b WHERE b.SourceBank=i.bank COLLATE DATABASE_DEFAULT AND b.Enabled=1),'') END LegacyBank,
 i.paid InstrumentAmount,ISNULL((SELECT SUM(a.amount) FROM #a a WHERE a.pe=i.pe),0) AppliedAmount,
 CASE WHEN i.mode='Cash' THEN 'C' WHEN i.checkdate<=@posting THEN 'C'
      WHEN i.checkdate>GETDATE() THEN 'D' ELSE 'G' END LegacyType
 FROM #i i ORDER BY i.idx;
 SELECT i.instrument_key InstrumentKey,a.legacy LegacyInvoice,a.doc SourceInvoice,
 a.amount AppliedAmount,a.si_date InvoiceDate,a.gross InvoiceGross
 FROM #a a JOIN #i i ON i.pe=a.pe ORDER BY i.idx,a.line;
 IF @Stage=0 RETURN;
 IF @@TRANCOUNT<>0 BEGIN RAISERROR('Unexpected transaction context.',16,1); RETURN; END;
 BEGIN TRY
  BEGIN TRAN;
  IF EXISTS(SELECT 1 FROM dbo.tORHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cORNo=@orno)
   RAISERROR('Test OR collision.',16,1);
  INSERT dbo.tORHed_EDI(cORNo,dORDate,cCustCode,cSMCode,cWhouse,cuserid,dentry,cstatus,nevat,cremarks)
   VALUES(@orno,@posting,@cust,@sm,@wh,'EDI',GETDATE(),'ACTIVE',0,'Collection Receipt test staging: '+@CollectionReceipt);
  INSERT dbo.tORDet_EDI(cORNO,cCheckNO,cBankCode,dCheckDate,nAmt,nAppliedAmt,cType,dDateCleared)
   SELECT @orno,CASE WHEN i.mode='Cash' THEN 'CASH' ELSE i.checkno END,
   CASE WHEN i.mode='Cash' THEN 'CASH' ELSE (SELECT MAX(b.LegacyBankCode) FROM dbo.tEDIReceivableBankMap b
     WHERE b.SourceBank=i.bank COLLATE DATABASE_DEFAULT AND b.Enabled=1) END,
   CASE WHEN i.mode='Cash' THEN @posting ELSE i.checkdate END,i.paid,
   ISNULL((SELECT SUM(a.amount) FROM #a a WHERE a.pe=i.pe),0),
   CASE WHEN i.mode='Cash' THEN 'C' WHEN i.checkdate<=@posting THEN 'C'
     WHEN i.checkdate>GETDATE() THEN 'D' ELSE 'G' END,
   CASE WHEN i.mode='Cash' OR i.checkdate<=@posting THEN @posting ELSE NULL END
   FROM #i i;
  INSERT dbo.tORDet2_EDI(cORNo,cCheckNo,cDocType,cDocNo,dDocDate,nDocBalance,nAmtApplied,
   nevat,nnetamt,ccustcode,csmcode,nfob,Form2307,dApplied,cAppBy)
   SELECT @orno,CASE WHEN i.mode='Cash' THEN 'CASH' ELSE i.checkno END,'SI',a.legacy,
   a.si_date,h.nSIAmt-h.nPaidAmt-h.nPDCamt-h.nEVAT,a.amount,0,a.amount,@cust,@sm,0,NULL,i.pe_posting,'EDI'
   FROM #a a JOIN #i i ON i.pe=a.pe JOIN dbo.tSIHed_EDI h
   ON h.cSINo=a.legacy COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE';
  IF (SELECT COUNT(*) FROM dbo.tORHed_EDI WHERE cORNo=@orno)<>1
   OR (SELECT COUNT(*) FROM dbo.tORDet_EDI WHERE cORNO=@orno)<>(SELECT COUNT(*) FROM #i)
   OR (SELECT COUNT(*) FROM dbo.tORDet2_EDI WHERE cORNo=@orno)<>(SELECT COUNT(*) FROM #a)
   RAISERROR('Staging row count verification failed.',16,1);
  COMMIT;
  SELECT 'STAGED_TO_EDI_TABLES_ONLY' EDIAction,@CollectionReceipt SourceCollection,@orno TestOR,
   (SELECT COUNT(*) FROM #i) TenderRows,(SELECT COUNT(*) FROM #a) ApplicationRows;
 END TRY
 BEGIN CATCH
  IF XACT_STATE()<>0 ROLLBACK;
  SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err);
 END CATCH;
END