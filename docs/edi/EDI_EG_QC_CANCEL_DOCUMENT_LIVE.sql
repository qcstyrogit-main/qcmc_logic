ALTER PROCEDURE dbo.sp_EDI_EG_UpdateCancelledDocument_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @DocumentType varchar(2),@SourceDocument varchar(140),@Post bit=0 AS
BEGIN
 SET NOCOUNT ON; SET XACT_ABORT ON;
 IF DB_NAME()<>'ARIS' OR @DocumentType NOT IN ('SO','DR','SI','OR','CM','SR','DM') OR @SourceDocument IS NULL OR @SourceDocument LIKE '%[^A-Za-z0-9-]%' OR @Post IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Invalid cancellation request.',16,1); RETURN; END;
 DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@table nvarchar(50),@partyfield nvarchar(50),@numberfield nvarchar(100),@integration varchar(50),@legacy varchar(10),@modified datetime,@sourcewh varchar(140),@legacywh varchar(10),@cust varchar(5),@status varchar(10),@trace nvarchar(max),@action varchar(12),@related varchar(140),@cm varchar(10),@lock int,@err nvarchar(2048),@ready bit,@resource nvarchar(255);
 SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
 SET @table=CASE @DocumentType WHEN 'SO' THEN 'tabSales Order' WHEN 'DR' THEN 'tabDelivery Note' WHEN 'OR' THEN 'tabPayment Entry' WHEN 'DM' THEN 'tabJournal Entry' ELSE 'tabSales Invoice' END;
 SET @partyfield=CASE WHEN @DocumentType='OR' THEN 'party' ELSE 'customer' END;
 SET @numberfield=CASE @DocumentType WHEN 'SO' THEN 's.name' WHEN 'DR' THEN 's.custom_dr_number' WHEN 'SI' THEN 's.custom_invoice_number' ELSE 'NULL' END;
 CREATE TABLE #source(company varchar(140),ds int,modified datetime,customer varchar(140),cust varchar(140),legacy varchar(140),wh varchar(140),ret int,mode varchar(140),reference_count int,related varchar(140));
 IF @DocumentType='DM'
 SET @r=N'SELECT s.company,s.docstatus,s.modified,a.party,c.custom_legacy_qc_code,NULL,NULL,0,NULL,0,NULL FROM '+@db+N'tabJournal Entry'+NCHAR(96)+N' s JOIN '+@db+N'tabJournal Entry Account'+NCHAR(96)+N' a ON a.parent=s.name AND a.party_type=''Customer'' AND a.debit>0 JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=a.party WHERE s.name='''+@SourceDocument+''' AND s.voucher_type=''Debit Note''';
 ELSE IF @DocumentType='OR'
 SET @r=N'SELECT s.company,s.docstatus,s.modified,s.party,c.custom_legacy_qc_code,NULL,NULL,0,s.mode_of_payment,0,NULL FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' s JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.party WHERE s.name='''+@SourceDocument+''' AND s.payment_type=''Receive'' AND s.party_type=''Customer'' AND IFNULL(s.custom_intercompany_source_payment_entry,'''')='''' AND IFNULL(s.custom_intercompany_target_payment_entry,'''')=''''';
 ELSE
 SET @r=N'SELECT s.company,s.docstatus,s.modified,s.customer,c.custom_legacy_qc_code,'+@numberfield+N','+CASE WHEN @DocumentType IN ('CM','SR') THEN N'o.set_warehouse' ELSE N's.set_warehouse' END+N','+CASE WHEN @DocumentType='SO' THEN N'0' ELSE N's.is_return' END+N',NULL,0,'+CASE WHEN @DocumentType IN ('CM','SR') THEN N's.return_against' ELSE N'NULL' END+N' FROM '+@db+@table+NCHAR(96)+N' s JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer'+CASE WHEN @DocumentType IN ('CM','SR') THEN N' JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against AND o.company=s.company AND o.customer=s.customer' ELSE N'' END+N' WHERE s.name='''+@SourceDocument+'''';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #source EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #source)<>1 OR EXISTS(SELECT 1 FROM #source WHERE company<>'QC Styropackaging Corporation' OR ds<>2 OR modified IS NULL OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR ret<>CASE WHEN @DocumentType IN ('CM','SR') THEN 1 ELSE 0 END OR (@DocumentType='OR' AND (mode NOT IN ('Cash','Cheque'))) OR (@DocumentType IN ('SO','DR','SI') AND ISNULL(LEN(legacy),0) NOT BETWEEN 1 AND 10)) BEGIN RAISERROR('Unique cancelled source document with supported identity required.',16,1); RETURN; END;
 SELECT @modified=modified,@cust=cust,@legacy=legacy,@sourcewh=wh,@related=related FROM #source;
 EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@sourcewh,@LegacyWarehouse=@legacywh OUTPUT,@LegacyCustomer=@cust;
 IF @DocumentType='SO' AND @sourcewh IN ('FG - EDSA','FG - Guyong') SET @legacywh='GUYON';
 SET @integration=CASE @DocumentType WHEN 'SO' THEN 'SalesOrder_QC_LIVE' WHEN 'DR' THEN 'DeliveryNote_QC_LIVE' WHEN 'SI' THEN 'SalesInvoice_QC_LIVE' WHEN 'CM' THEN 'CreditMemo_QC_LIVE' WHEN 'SR' THEN 'SalesReturn_QC_LIVE' WHEN 'DM' THEN 'DebitMemo_QC_LIVE' WHEN 'OR' THEN CASE WHEN EXISTS(SELECT 1 FROM #source WHERE mode='Cash') THEN 'PaymentEntry_QC_LIVE' ELSE 'PaymentEntryCheque_QC_LIVE' END END;
 IF @DocumentType IN ('OR','CM','SR','DM')
 BEGIN
 IF (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType=CASE WHEN @DocumentType='OR' THEN 'LIVE:Payment Entry' WHEN @DocumentType='DM' THEN 'LIVE:Journal Entry' ELSE 'LIVE:Sales Invoice' END AND SourceDocumentNo=@SourceDocument AND LegacyDocType=@DocumentType)<>1 BEGIN SELECT 'UNTRACKED_CANCELLED' EDIAction,@SourceDocument SourceDocument; RETURN; END;
 SELECT @legacy=LegacyDocumentNo FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType=CASE WHEN @DocumentType='OR' THEN 'LIVE:Payment Entry' WHEN @DocumentType='DM' THEN 'LIVE:Journal Entry' ELSE 'LIVE:Sales Invoice' END AND SourceDocumentNo=@SourceDocument AND LegacyDocType=@DocumentType;
 END;
 IF @DocumentType='SR'
 BEGIN
 DECLARE @returnDN varchar(140);
 SELECT @returnDN=SourceDetailKey FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Sales Invoice' AND SourceDocumentNo=@SourceDocument AND LegacyDocType='SR' AND LegacyDocumentNo=@legacy;
 IF @returnDN IS NULL OR @returnDN NOT LIKE 'MAT-DN-%' OR @returnDN LIKE '%[^A-Za-z0-9-]%' BEGIN RAISERROR('Mapped return DN identity missing.',16,1); RETURN; END;
 CREATE TABLE #returnroute(ds int,warehouse varchar(140));
 SET @r=N'SELECT DISTINCT r.docstatus,i.warehouse FROM '+@db+N'tabDelivery Note'+NCHAR(96)+N' r JOIN '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i ON i.parent=r.name WHERE r.name='''+@returnDN+''' AND r.company=''QC Styropackaging Corporation'' AND r.is_return=1';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #returnroute EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #returnroute)<>1 OR EXISTS(SELECT 1 FROM #returnroute WHERE ds<>2) BEGIN RAISERROR('Cancelled return DN with unique warehouse required.',16,1); RETURN; END;
 SELECT @sourcewh=warehouse FROM #returnroute;
 SET @legacywh=CASE @sourcewh WHEN 'HO - Guyong' THEN 'GUYHO' WHEN 'HO - Sta Clara' THEN 'STAHO' END;
 END;
 IF @DocumentType='OR'
 BEGIN
 SELECT @legacywh=cWhouse FROM dbo.tORHed WHERE cORNo=@legacy AND cCustCode=@cust;
 IF (SELECT COUNT(*) FROM dbo.tEDISettings WHERE IntegrationName=@integration AND LegacyWarehouse=@legacywh AND PilotOrder IS NULL)=1
 SELECT @sourcewh=SourceWarehouse FROM dbo.tEDISettings WHERE IntegrationName=@integration AND LegacyWarehouse=@legacywh AND PilotOrder IS NULL;
 END;
 IF @DocumentType<>'DM' AND @legacywh IS NULL BEGIN SELECT 'WAREHOUSE_REVIEW' EDIAction,@SourceDocument SourceDocument; RETURN; END;
 SET @ready=0;
 IF EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName=@integration AND Enabled=1 AND (@DocumentType='DM' OR (SourceWarehouse=@sourcewh AND LegacyWarehouse=@legacywh)) AND CutoverDate<=@modified AND PilotOrder IS NULL) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
 BEGIN TRY
 BEGIN TRANSACTION;
 EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('EDI lock unavailable.',16,1);
 SET @resource=CASE @DocumentType WHEN 'SO' THEN 'EDI_LIVE_SAMPLE_SO_' WHEN 'DR' THEN 'EDI_LIVE_SAMPLE_DR_' WHEN 'SI' THEN 'EDI_LIVE_SI_' ELSE 'EDI_LIVE_CANCEL_' END+UPPER(@legacy);
 EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('Document lock unavailable.',16,1);
 SELECT @trace=SyncedSnapshot,@action=LastAction FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND DocumentNo=@SourceDocument AND Status='Synced';
 IF @trace IS NULL OR LEFT(@trace,CHARINDEX('|',@trace+'|')-1)<>@legacy OR @action NOT IN ('INSERT','UPDATE','CANCEL') BEGIN COMMIT; SELECT 'UNTRACKED_CANCELLED' EDIAction,@legacy LegacyNo,@SourceDocument SourceDocument; RETURN; END;
 IF @DocumentType='SO' SELECT @status=cstatus FROM dbo.tSalesOrderHed WITH(UPDLOCK,HOLDLOCK) WHERE cSONo=@legacy AND cCustCode=@cust AND DefaultWhouse=@legacywh;
 IF @DocumentType='DR' SELECT @status=cstatus FROM dbo.tDRHed WITH(UPDLOCK,HOLDLOCK) WHERE cDRNo=@legacy AND cCustCode=@cust AND cWhouse=@legacywh;
 IF @DocumentType='SI' SELECT @status=cstatus FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@legacy AND cCustCode=@cust AND cWHCode=@legacywh AND cSItype='CH';
 IF @DocumentType='OR' SELECT @status=cstatus FROM dbo.tORHed WITH(UPDLOCK,HOLDLOCK) WHERE cORNo=@legacy AND cCustCode=@cust AND cWhouse=@legacywh;
 IF @DocumentType='DM' SELECT @status=cstatus FROM dbo.tDMCMHed WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@legacy AND cCustCode=@cust AND cMemoType='DM' AND cuserid='EDI';
 IF @DocumentType='CM' SELECT @status=cstatus FROM dbo.tDMCMHed WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@legacy AND cCustCode=@cust AND cMemoType='CM';
 IF @DocumentType='SR' SELECT @status=cstatus FROM dbo.tSaleRetHed WITH(UPDLOCK,HOLDLOCK) WHERE cSRNo=@legacy AND cCustCode=@cust AND cWhouse=@legacywh;
 IF @status IS NULL RAISERROR('Tracked legacy document missing or identity mismatch.',16,1);
 IF @status='CANCELLED' AND @action='CANCEL' BEGIN COMMIT; SELECT 'SKIP' EDIAction,@legacy LegacyNo; RETURN 10; END;
 IF @status='CANCELLED' OR @action='CANCEL' RAISERROR('Inconsistent cancellation history.',16,1);
 IF @DocumentType='SO' AND (@status NOT IN ('APPROVED','ACTIVE','CLOSED') OR EXISTS(SELECT 1 FROM dbo.tDRHed WHERE cSONo=@legacy AND cstatus<>'CANCELLED') OR EXISTS(SELECT 1 FROM dbo.tSalesOrderDet WHERE cSONo=@legacy AND (ISNULL(nqtydel,0)<>0 OR ISNULL(nWTqty,0)<>0))) RAISERROR('Cancel dependent deliveries/transfers before SO.',16,1);
 IF @DocumentType='DR' AND (@status NOT IN ('ACTIVE','SUBMITTED','W/SI') OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cDRNO=@legacy AND cstatus<>'CANCELLED') OR EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE DRNo=@legacy AND cstatus<>'CANCELLED')) RAISERROR('Cancel dependent invoice/returns before DR.',16,1);
 IF @DocumentType='SI' AND (@status<>'ACTIVE' OR EXISTS(SELECT 1 FROM dbo.tORDet2 d JOIN dbo.tORHed h ON h.cORNo=d.cORNo AND h.cstatus<>'CANCELLED' WHERE d.cDocType='SI' AND d.cDocNo=@legacy) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cDocType='SI' AND cDocNo=@legacy) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSINo=@legacy) OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@legacy AND (nPaidAmt<>0 OR nPDCamt<>0 OR nEVAT<>0))) RAISERROR('Cancel or resolve active invoice applications first.',16,1);
 IF @DocumentType='DM' AND (@status<>'ACTIVE' OR EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@legacy AND (nAmtPaid<>0 OR nPDCamt<>0)) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy) OR EXISTS(SELECT 1 FROM dbo.tORDet2 d JOIN dbo.tORHed h ON h.cORNo=d.cORNo AND h.cstatus<>'CANCELLED' WHERE d.cDocType='DM' AND d.cDocNo=@legacy)) RAISERROR('Resolve active debit memo applications first.',16,1);
 DECLARE @cancelAppPrior nvarchar(max),@cancelAppActual nvarchar(max),@cancelAppCount int,@cancelAppSI varchar(10),@cancelAppAmt decimal(22,2);
 IF @DocumentType='CM' BEGIN
 IF @status<>'ACTIVE' OR EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@legacy AND ISNULL(nPDCamt,0)<>0) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND (cDocType<>'SI' OR nAppliedAmt<=0)) OR EXISTS(SELECT 1 FROM dbo.tORDet2 d JOIN dbo.tORHed h ON h.cORNo=d.cORNo AND h.cstatus<>'CANCELLED' WHERE d.cDocType='CM' AND d.cDocNo=@legacy) RAISERROR('Unsupported memo application or cancellation identity.',16,1);
 SELECT @cancelAppCount=COUNT(*) FROM dbo.tDMCMDet2 WITH(UPDLOCK,HOLDLOCK) WHERE cMemoNo=@legacy;
 SELECT @cancelAppActual=CONVERT(nvarchar(max),(SELECT CONVERT(varchar(10),RTRIM(cDocNo)) si,cDocDate dt,CONVERT(decimal(22,2),nDocAmt) balance,CONVERT(decimal(22,2),nAppliedAmt) amt,dApplied applied FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND cDocType='SI' ORDER BY cDocNo FOR XML RAW('app'),ROOT('applications'),TYPE));
 SELECT @cancelAppPrior=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='CreditApplications_QC_LIVE' AND DocumentNo=@SourceDocument AND Status='Synced';
 IF @cancelAppCount>0 AND (@cancelAppPrior IS NULL OR @cancelAppPrior<>@cancelAppActual) RAISERROR('Memo application snapshot missing or drift detected.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@legacy AND nAmtPaid=ISNULL((SELECT SUM(nAppliedAmt) FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy),0)) RAISERROR('Memo paid amount differs from application rows.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tDMCMDet2 d WHERE d.cMemoNo=@legacy AND (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cSINo=d.cDocNo AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cSItype='CH')<>1) RAISERROR('Memo application target identity invalid.',16,1);
 END;
 IF @DocumentType='SR' AND (@status<>'ACTIVE' OR EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE cSRNo=@legacy AND (nPaidAmt<>0 OR nPDCamt<>0)) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSRNo=@legacy) OR EXISTS(SELECT 1 FROM dbo.tORDet2 d JOIN dbo.tORHed h ON h.cORNo=d.cORNo AND h.cstatus<>'CANCELLED' WHERE d.cDocType='SR' AND d.cDocNo=@legacy)) RAISERROR('Resolve active return applications first.',16,1);
 IF @DocumentType='SR'
 BEGIN
 DECLARE @rdn varchar(140);
 SELECT @rdn=SourceDetailKey FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Sales Invoice' AND SourceDocumentNo=@SourceDocument AND LegacyDocType='SR' AND LegacyDocumentNo=@legacy;
 IF @rdn IS NULL OR @rdn LIKE '%[^A-Za-z0-9-]%' OR @rdn NOT LIKE 'MAT-DN-%' RAISERROR('Mapped return DN missing.',16,1);
 CREATE TABLE #returnstatus(ds int);
 SET @r=N'SELECT docstatus FROM '+@db+N'tabDelivery Note'+NCHAR(96)+N' WHERE name='''+@rdn+''' AND company=''QC Styropackaging Corporation'' AND is_return=1';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #returnstatus EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #returnstatus WHERE ds=2)<>1 RAISERROR('Both linked return documents must be cancelled.',16,1);
 END;
 IF @DocumentType='OR'
 BEGIN
 IF @status<>'ACTIVE' OR (SELECT COUNT(*) FROM dbo.tORDet WHERE cORNo=@legacy AND cType IN ('C','D','G'))<>1 OR (SELECT COUNT(*) FROM dbo.tORDet WHERE cORNo=@legacy)<>1 RAISERROR('Unsupported receipt structure or status.',16,1);
 IF (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@SourceDocument AND LegacyDocType='CM' AND SourceDetailKey='COLLECTION-DISCOUNT')>1 RAISERROR('Ambiguous generated memo mapping.',16,1);
 SELECT @cm=LegacyDocumentNo FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=N'QC Styropackaging Corporation' AND SourceDocType='LIVE:Payment Entry' AND SourceDocumentNo=@SourceDocument AND LegacyDocType='CM' AND SourceDetailKey='COLLECTION-DISCOUNT';
 IF EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cORNo=@legacy AND (cDocType NOT IN ('SI','CM','DM') OR (cDocType='CM' AND ( @cm IS NULL OR cDocNo<>@cm)))) OR (@cm IS NOT NULL AND ((SELECT COUNT(*) FROM dbo.tDMCMHed WHERE cMemoNo=@cm AND cMemoType='CM' AND cCustCode=@cust AND cstatus='ACTIVE')<>1 OR (SELECT COUNT(*) FROM dbo.tORDet2 WHERE cORNo=@legacy AND cDocType='CM' AND cDocNo=@cm)<>1 OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='CM' AND cDocNo=@cm AND cORNo<>@legacy) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@cm))) RAISERROR('Receipt or generated memo has unsupported applications.',16,1);
 CREATE TABLE #dmReverse(memo varchar(10) NOT NULL PRIMARY KEY,applied decimal(22,2),paidBefore decimal(22,2),pdcBefore decimal(22,2),instrument char(1));
 IF EXISTS(SELECT 1 FROM dbo.tORDet2 a WHERE a.cORNo=@legacy AND a.cDocType='DM' AND (a.nAmtApplied<=0 OR ISNULL(a.nevat,0)<>0 OR a.ccustcode<>@cust OR (SELECT COUNT(*) FROM dbo.tDMCMHed m WITH(UPDLOCK,HOLDLOCK) WHERE m.cMemoNo=a.cDocNo AND m.cMemoType='DM' AND m.cCustCode=@cust AND m.cstatus='ACTIVE')<>1 OR (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap m JOIN dbo.tEDITransaction t ON t.IntegrationName='DebitMemo_QC_LIVE' AND t.DocumentNo=m.SourceDocumentNo AND t.Status='Synced' AND t.LastAction IN ('INSERT','UPDATE','SKIP') AND t.SyncedSnapshot=m.LegacyDocumentNo WHERE m.SourceCompany=N'QC Styropackaging Corporation' AND m.SourceDocType='LIVE:Journal Entry' AND m.SourceDetailKey='' AND m.LegacyDocType='DM' AND m.LegacyDocumentNo=a.cDocNo)<>1)) RAISERROR('Debit memo cancellation application identity invalid.',16,1);
 INSERT #dmReverse SELECT a.cDocNo,SUM(a.nAmtApplied),m.nAmtPaid,ISNULL(m.nPDCamt,0),d.cType FROM dbo.tORDet2 a JOIN dbo.tDMCMHed m ON m.cMemoNo=a.cDocNo JOIN dbo.tORDet d ON d.cORNo=a.cORNo AND d.cCheckNo=a.cCheckNo WHERE a.cORNo=@legacy AND a.cDocType='DM' GROUP BY a.cDocNo,m.nAmtPaid,m.nPDCamt,d.cType;
 IF EXISTS(SELECT 1 FROM #dmReverse WHERE (instrument='D' AND pdcBefore<applied) OR (instrument IN ('C','G') AND paidBefore<applied)) RAISERROR('Debit memo reversal balance invalid.',16,1);
 END;
 IF @Post=0 BEGIN COMMIT; SELECT 'PREVIEW_CANCEL' EDIAction,@DocumentType DocumentType,@SourceDocument SourceDocument,@legacy LegacyNo,@status CurrentStatus,@cm OwnedDiscountCM,@ready PostingEnabled,@cancelAppCount CMApplicationsToRemove; RETURN; END;
 IF @ready<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND Enabled=1 AND (@DocumentType='DM' OR (SourceWarehouse=@sourcewh AND LegacyWarehouse=@legacywh)) AND CutoverDate<=@modified AND PilotOrder IS NULL) RAISERROR('Cancellation posting disabled or identity exempt.',16,1);
 IF @DocumentType='SO' BEGIN
 UPDATE dbo.tSalesOrderHed SET cstatus='CANCELLED',dCancelDate=@modified,dmodidate=@modified,cmodiby='EDI' WHERE cSONo=@legacy AND cstatus=@status;
 IF @@ROWCOUNT<>1 RAISERROR('SO cancellation row mismatch.',16,1);
 UPDATE dbo.tSalesOrderOtherInstruction SET Status='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cSONo=@legacy AND Status<>'CANCELLED';
 END;
 IF @DocumentType='DR' BEGIN UPDATE dbo.tDRHed SET cstatus='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cDRNo=@legacy AND cstatus=@status; IF @@ROWCOUNT<>1 RAISERROR('DR cancellation row mismatch.',16,1); END;
 IF @DocumentType='SI' BEGIN UPDATE dbo.tSIHed SET cstatus='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cSINo=@legacy AND cstatus=@status; IF @@ROWCOUNT<>1 RAISERROR('SI cancellation row mismatch.',16,1); END;
 IF @DocumentType='DM' BEGIN UPDATE dbo.tDMCMHed SET cstatus='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cMemoNo=@legacy AND cstatus=@status; IF @@ROWCOUNT<>1 RAISERROR('DM cancellation row mismatch.',16,1); END;
 IF @DocumentType='CM' BEGIN
 IF @cancelAppCount>0 BEGIN
 DECLARE cancelApps CURSOR LOCAL FAST_FORWARD FOR SELECT cDocNo,nAppliedAmt FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND cDocType='SI' ORDER BY cDocNo;
 OPEN cancelApps; FETCH NEXT FROM cancelApps INTO @cancelAppSI,@cancelAppAmt;
 WHILE @@FETCH_STATUS=0 BEGIN
 DELETE dbo.tDMCMDet2 WHERE cMemoNo=@legacy AND cDocType='SI' AND cDocNo=@cancelAppSI AND nAppliedAmt=@cancelAppAmt;
 IF @@ROWCOUNT<>1 RAISERROR('Memo cancellation application row mismatch.',16,1);
 FETCH NEXT FROM cancelApps INTO @cancelAppSI,@cancelAppAmt;
 END;
 CLOSE cancelApps; DEALLOCATE cancelApps;
 END;
 IF EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cMemoNo=@legacy) OR NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed WHERE cMemoNo=@legacy AND nAmtPaid=0 AND ISNULL(nPDCamt,0)=0) RAISERROR('Native memo unapplication did not reconcile.',16,1);
 UPDATE dbo.tDMCMHed SET cstatus='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cMemoNo=@legacy AND cstatus=@status;
 IF @@ROWCOUNT<>1 RAISERROR('CM cancellation row mismatch.',16,1);
 UPDATE dbo.tEDITransaction SET SyncedSnapshot=N'<applications/>',LastAction='CANCEL',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName='CreditApplications_QC_LIVE' AND DocumentNo=@SourceDocument AND Status='Synced';
 END;
 IF @DocumentType='SR' BEGIN UPDATE dbo.tSaleRetHed SET cstatus='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cSRNo=@legacy AND cstatus=@status; IF @@ROWCOUNT<>1 RAISERROR('SR cancellation row mismatch.',16,1); END;
 IF @DocumentType='OR' BEGIN
 UPDATE dbo.tORHed SET cstatus='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cORNo=@legacy AND cstatus=@status;
 IF @@ROWCOUNT<>1 RAISERROR('OR cancellation row mismatch.',16,1);
 IF EXISTS(SELECT 1 FROM #dmReverse x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDMCMHed m WHERE m.cMemoNo=x.memo AND m.cstatus='ACTIVE' AND m.nAmtPaid=x.paidBefore-CASE WHEN x.instrument IN ('C','G') THEN x.applied ELSE 0 END AND ISNULL(m.nPDCamt,0)=x.pdcBefore-CASE WHEN x.instrument='D' THEN x.applied ELSE 0 END)) RAISERROR('Native OR reversal did not restore debit memo balance.',16,1);
 IF @cm IS NOT NULL BEGIN UPDATE dbo.tDMCMHed SET cstatus='CANCELLED',dmodidate=@modified,cmodiby='EDI' WHERE cMemoNo=@cm AND cstatus='ACTIVE' AND nAmtPaid=0 AND nPDCamt=0; IF @@ROWCOUNT<>1 RAISERROR('Native OR reversal did not release generated memo.',16,1); END;
 END;
 UPDATE dbo.tEDITransaction SET LastAction='CANCEL',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),ErrorMessage=NULL,RetryCount=0 WHERE IntegrationName=@integration AND DocumentNo=@SourceDocument AND Status='Synced';
 IF @@ROWCOUNT<>1 RAISERROR('Tracking update mismatch.',16,1);
 INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@integration,@SourceDocument,'CANCEL','Synced',GETDATE(),'Native trigger-owned cancellation');
 COMMIT; SELECT 'CANCEL' EDIAction,@legacy LegacyNo,@cm OwnedDiscountCM; RETURN 10;
 END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END