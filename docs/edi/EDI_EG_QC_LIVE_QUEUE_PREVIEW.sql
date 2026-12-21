CREATE PROCEDURE dbo.sp_EDI_EG_PreviewLiveQueue
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @FromModified datetime,@ToModified datetime,@MaxPerType int=200 AS
BEGIN
SET NOCOUNT ON;
IF DB_NAME()<>'ARIS' OR @FromModified IS NULL OR @ToModified IS NULL OR @FromModified>=@ToModified OR DATEDIFF(day,@FromModified,@ToModified)>7 OR @MaxPerType IS NULL OR @MaxPerType NOT BETWEEN 1 AND 1000 BEGIN RAISERROR('Specify a bounded modified-time window of at most seven days and limit 1 to 1000.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@f varchar(19),@t varchar(19),@lim varchar(12),@filter nvarchar(500);
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
SET @f=CONVERT(varchar(19),@FromModified,120); SET @t=CONVERT(varchar(19),@ToModified,120); SET @lim=CONVERT(varchar(12),@MaxPerType+1);
SET @filter=N' AND s.company=''QC Styropackaging Corporation'' AND s.modified>='''+@f+''' AND s.modified<'''+@t+''' ORDER BY s.modified,s.name LIMIT '+@lim;
CREATE TABLE #q(SourceType varchar(20),DocumentNo varchar(140),SourceStatus int,Modified datetime,Warehouse varchar(140),LegacyNo varchar(140),SourceRef varchar(140),LegacyRef varchar(140),Mode varchar(140),ReferenceCount int);
SET @r=N'SELECT ''SO'',s.name,s.docstatus,s.modified,s.set_warehouse,s.name,NULL,NULL,s.status,0 FROM '+@db+N'tabSales Order'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.is_return=1,''RETURN_DN'',''DR''),s.name,s.docstatus,s.modified,s.set_warehouse,s.custom_dr_number,IF(s.is_return=1,s.return_against,(SELECT MIN(i.against_sales_order) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name)),NULL,NULL,(SELECT COUNT(DISTINCT NULLIF(i.against_sales_order,'''')) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabDelivery Note'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT CASE WHEN s.is_return=0 THEN ''SI'' WHEN s.update_stock=1 OR EXISTS(SELECT 1 FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i JOIN '+@db+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent=s.name AND d.is_return=1) THEN ''SR'' ELSE ''CM'' END,s.name,s.docstatus,s.modified,IF(s.is_return=1,COALESCE(o.set_warehouse,s.set_warehouse),s.set_warehouse),s.custom_invoice_number,s.return_against,s.custom_delivery_number,NULL,0 FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT ''OR'',s.name,s.docstatus,s.modified,(SELECT MIN(i.set_warehouse) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),NULL,(SELECT MIN(r.reference_name) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name),(SELECT MIN(i.custom_invoice_number) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),s.mode_of_payment,(SELECT COUNT(*) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name) FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' s WHERE s.payment_type=''Receive'''+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.voucher_type=''Debit Note'',''DM'',''JE_CREDIT''),s.name,s.docstatus,s.modified,NULL,NULL,NULL,NULL,s.voucher_type,0 FROM '+@db+N'tabJournal Entry'+NCHAR(96)+N' s WHERE s.voucher_type IN (''Debit Note'',''Credit Note'')'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SELECT CASE WHEN SourceType IN ('DR','RETURN_DN') THEN 'DN' WHEN SourceType IN ('SI','SR','CM') THEN 'SI' WHEN SourceType IN ('DM','JE_CREDIT') THEN 'JE' ELSE SourceType END SourceFamily,COUNT(*) Retrieved,CASE WHEN COUNT(*)>@MaxPerType THEN 1 ELSE 0 END MoreRows FROM #q GROUP BY CASE WHEN SourceType IN ('DR','RETURN_DN') THEN 'DN' WHEN SourceType IN ('SI','SR','CM') THEN 'SI' WHEN SourceType IN ('DM','JE_CREDIT') THEN 'JE' ELSE SourceType END;
SELECT q.*,CASE q.SourceType WHEN 'SI' THEN 'SalesInvoice_QC_LIVE' WHEN 'CM' THEN 'CreditMemo_QC_LIVE' WHEN 'OR' THEN CASE WHEN q.Mode='Cash' THEN 'PaymentEntry_QC_LIVE' WHEN q.Mode='Cheque' THEN 'PaymentEntryCheque_QC_LIVE' ELSE NULL END ELSE NULL END IntegrationName,CASE WHEN q.SourceType='SI' THEN q.LegacyNo WHEN q.SourceType IN ('CM','SR','OR') THEN (SELECT MAX(m.LegacyDocumentNo) FROM dbo.tEDIReceivableDocumentMap m WHERE m.SourceCompany=N'QC Styropackaging Corporation' AND m.SourceDocType=CASE WHEN q.SourceType='OR' THEN 'LIVE:Payment Entry' ELSE 'LIVE:Sales Invoice' END AND m.SourceDocumentNo=q.DocumentNo COLLATE DATABASE_DEFAULT AND m.SourceDetailKey='' AND m.LegacyDocType=q.SourceType) ELSE q.LegacyNo END MappedNo INTO #work FROM #q q;
SELECT w.*,t.Status TrackingStatus,t.LastAction,t.LastSyncDate,CASE WHEN EXISTS(SELECT 1 FROM dbo.tEDISettings s WHERE s.IntegrationName=w.IntegrationName AND s.Enabled=1 AND s.SourceWarehouse=w.Warehouse COLLATE DATABASE_DEFAULT) THEN 1 ELSE 0 END SettingEnabled,
CASE
WHEN w.SourceStatus=0 THEN 'DRAFT'
WHEN w.SourceStatus=2 THEN CASE WHEN t.DocumentNo IS NULL THEN 'UNTRACKED_CANCELLED' ELSE 'CANCELLATION_WRITER_PENDING' END
WHEN w.SourceStatus<>1 THEN 'SOURCE_STATUS_REVIEW'
WHEN w.SourceType IN ('RETURN_DN','SR') THEN 'RETURN_WRITER_OR_GRADE_REVIEW'
WHEN w.SourceType IN ('DM','JE_CREDIT') THEN 'MEMO_JOURNAL_MAPPING_REVIEW'
WHEN ISNULL(w.Warehouse,'') NOT IN ('FG - EDSA','FG - Guyong','FG - Sta. Clara') THEN 'WAREHOUSE_REVIEW'
WHEN w.SourceType='SO' THEN 'AUTOMATED_SO_WRITER_PENDING'
WHEN w.SourceType='DR' AND (ISNULL(LEN(w.LegacyNo),0) NOT BETWEEN 1 AND 10 OR w.ReferenceCount<>1 OR ISNULL(w.SourceRef,'')='') THEN 'DR_REFERENCE_REVIEW'
WHEN w.SourceType='DR' THEN 'AUTOMATED_DR_WRITER_PENDING'
WHEN w.SourceType='SI' AND (ISNULL(LEN(w.LegacyNo),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(w.LegacyRef),0) NOT BETWEEN 1 AND 10) THEN 'SI_REFERENCE_REVIEW'
WHEN w.SourceType='SI' AND NOT EXISTS(SELECT 1 FROM dbo.tDRHed h WHERE h.cDRNo=w.LegacyRef COLLATE DATABASE_DEFAULT AND h.cstatus IN ('SUBMITTED','ACTIVE')) THEN 'MISSING_LIVE_DR'
WHEN w.SourceType='CM' AND ISNULL(w.SourceRef,'')='' THEN 'CM_ORIGINAL_INVOICE_REVIEW'
WHEN w.SourceType IN ('OR','CM') AND NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction x WHERE x.IntegrationName='SalesInvoice_QC_LIVE' AND x.DocumentNo=w.SourceRef COLLATE DATABASE_DEFAULT AND x.Status='Synced' AND x.LastAction='INSERT') THEN 'UNTRACKED_LIVE_SI'
WHEN w.SourceType='OR' AND (w.ReferenceCount<>1 OR w.Warehouse<>'FG - EDSA') THEN 'RECEIPT_REFERENCE_OR_ROUTE_REVIEW'
WHEN w.SourceType='OR' AND ISNULL(w.Mode,'') NOT IN ('Cash','Cheque') THEN 'PAYMENT_MODE_REVIEW'
WHEN w.SourceType='OR' AND NOT EXISTS(SELECT 1 FROM dbo.tEDIReceivableModeMap m WHERE m.SourceMode=w.Mode COLLATE DATABASE_DEFAULT AND m.Enabled=1) THEN 'PAYMENT_MODE_DISABLED'
WHEN w.SourceType='OR' AND w.Mode='Cheque' AND OBJECT_ID('dbo.sp_EDI_EG_PaymentEntryCheque_Live','P') IS NULL THEN 'CHEQUE_WRITER_PENDING'
WHEN t.DocumentNo IS NOT NULL AND t.Status='Synced' THEN 'TRACKED_RECHECK'
WHEN NOT EXISTS(SELECT 1 FROM dbo.tEDISettings s WHERE s.IntegrationName=w.IntegrationName AND s.Enabled=1 AND s.SourceWarehouse=w.Warehouse COLLATE DATABASE_DEFAULT) THEN 'POSTING_DISABLED'
ELSE 'MANUAL_PREVIEW_REQUIRED' END AS ReviewStatus INTO #result FROM #work w LEFT JOIN dbo.tEDITransaction t ON t.IntegrationName=w.IntegrationName COLLATE DATABASE_DEFAULT AND t.DocumentNo=w.DocumentNo COLLATE DATABASE_DEFAULT;
SELECT SourceType,ReviewStatus,COUNT(*) DocumentCount FROM #result GROUP BY SourceType,ReviewStatus ORDER BY SourceType,ReviewStatus;
SELECT * FROM #result ORDER BY Modified,DocumentNo;
END
