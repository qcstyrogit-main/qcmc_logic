CREATE PROCEDURE dbo.sp_EDI_EG_ReconcileLiveWindow
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @FromModified datetime,@ToModified datetime,@MaxPerType int=200 AS
BEGIN
SET NOCOUNT ON;
IF DB_NAME()<>'ARIS' OR @FromModified IS NULL OR @ToModified IS NULL OR @FromModified>=@ToModified OR DATEDIFF(day,@FromModified,@ToModified)>7 OR @MaxPerType IS NULL OR @MaxPerType NOT BETWEEN 1 AND 1000 BEGIN RAISERROR('Specify a bounded modified-time window of at most seven days and limit 1 to 1000.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@f varchar(19),@t varchar(19),@lim varchar(12),@filter nvarchar(500);
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
SET @f=CONVERT(varchar(19),@FromModified,120); SET @t=CONVERT(varchar(19),@ToModified,120); SET @lim=CONVERT(varchar(12),@MaxPerType+1);
SET @filter=N' AND s.company=''QC Styropackaging Corporation'' AND s.modified>='''+@f+''' AND s.modified<'''+@t+''' ORDER BY s.modified,s.name LIMIT '+@lim;
CREATE TABLE #q(SourceType varchar(20),DocumentNo varchar(140),SourceStatus int,Modified datetime,Warehouse varchar(140),LegacyNo varchar(140),SourceRef varchar(140),LegacyRef varchar(140),Mode varchar(140),ReferenceCount int,SourceAmount decimal(28,9),SourceLines int,ExpectedLegacyLines int);
SET @r=N'SELECT ''SO'',s.name,s.docstatus,s.modified,s.set_warehouse,s.name,NULL,NULL,s.status,0,s.grand_total,(SELECT COUNT(*) FROM '+@db+N'tabSales Order Item'+NCHAR(96)+N' i WHERE i.parent=s.name),(SELECT COUNT(DISTINCT UPPER(RTRIM(i.item_code))) FROM '+@db+N'tabSales Order Item'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabSales Order'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.is_return=1,''RETURN_DN'',''DR''),s.name,s.docstatus,s.modified,s.set_warehouse,s.custom_dr_number,IF(s.is_return=1,s.return_against,(SELECT MIN(i.against_sales_order) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name)),NULL,NULL,(SELECT COUNT(DISTINCT NULLIF(i.against_sales_order,'''')) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name),ABS(s.grand_total),(SELECT COUNT(*) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name),(SELECT COUNT(DISTINCT UPPER(RTRIM(i.item_code)),UPPER(RTRIM(COALESCE(NULLIF(i.custom_lot_number,''''),NULLIF(i.batch_no,''''),''-'')))) FROM '+@db+N'tabDelivery Note Item'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabDelivery Note'+NCHAR(96)+N' s WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT CASE WHEN s.is_return=0 THEN ''SI'' WHEN s.update_stock=1 OR EXISTS(SELECT 1 FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i JOIN '+@db+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent=s.name AND d.is_return=1) THEN ''SR'' ELSE ''CM'' END,s.name,s.docstatus,s.modified,IF(s.is_return=1,COALESCE(o.set_warehouse,s.set_warehouse),s.set_warehouse),s.custom_invoice_number,s.return_against,s.custom_delivery_number,NULL,0,ABS(s.grand_total),(SELECT COUNT(*) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i WHERE i.parent=s.name),(SELECT IF(s.is_return=0,COUNT(DISTINCT UPPER(RTRIM(i.item_code))),COUNT(*)) FROM '+@db+N'tabSales Invoice Item'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' o ON o.name=s.return_against WHERE 1=1'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT ''OR'',s.name,s.docstatus,s.modified,(SELECT MIN(i.set_warehouse) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),NULL,(SELECT MIN(r.reference_name) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name),(SELECT MIN(i.custom_invoice_number) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' i ON i.name=r.reference_name AND r.reference_doctype=''Sales Invoice'' WHERE r.parent=s.name),s.mode_of_payment,(SELECT COUNT(*) FROM '+@db+N'tabPayment Entry Reference'+NCHAR(96)+N' r WHERE r.parent=s.name),s.paid_amount,1,1 FROM '+@db+N'tabPayment Entry'+NCHAR(96)+N' s WHERE s.payment_type=''Receive'''+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;
SET @r=N'SELECT IF(s.voucher_type=''Debit Note'',''DM'',''JE_CREDIT''),s.name,s.docstatus,s.modified,NULL,NULL,NULL,NULL,s.voucher_type,0,s.total_debit,(SELECT COUNT(*) FROM '+@db+N'tabJournal Entry Account'+NCHAR(96)+N' i WHERE i.parent=s.name),(SELECT COUNT(*) FROM '+@db+N'tabJournal Entry Account'+NCHAR(96)+N' i WHERE i.parent=s.name) FROM '+@db+N'tabJournal Entry'+NCHAR(96)+N' s WHERE s.voucher_type IN (''Debit Note'',''Credit Note'')'+@filter;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #q EXEC sp_executesql @q;

-- A full family window must fit; never discard the extra sentinel row or advance a checkpoint on overflow.
IF EXISTS(SELECT 1 FROM #q GROUP BY CASE WHEN SourceType IN ('DR','RETURN_DN') THEN 'DN' WHEN SourceType IN ('SI','CM','SR') THEN 'SI' WHEN SourceType IN ('DM','JE_CREDIT') THEN 'JE' ELSE SourceType END HAVING COUNT(*)>@MaxPerType)
BEGIN SELECT 'WINDOW_OVERFLOW' EDIAction,@FromModified FromModified,@ToModified ToModified,@MaxPerType MaxPerType; RETURN; END;
SELECT q.*,CASE SourceType WHEN 'SO' THEN 'SalesOrder_QC_LIVE' WHEN 'DR' THEN 'DeliveryNote_QC_LIVE' WHEN 'SI' THEN 'SalesInvoice_QC_LIVE' WHEN 'CM' THEN 'CreditMemo_QC_LIVE' WHEN 'SR' THEN 'SalesReturn_QC_LIVE' WHEN 'OR' THEN CASE Mode WHEN 'Cash' THEN 'PaymentEntry_QC_LIVE' WHEN 'Cheque' THEN 'PaymentEntryCheque_QC_LIVE' END WHEN 'DM' THEN 'DebitMemo_QC_LIVE' END IntegrationName,
CASE WHEN SourceType IN ('SO','DR','SI') THEN LegacyNo WHEN SourceType IN ('OR','CM','SR','DM') THEN (SELECT MAX(m.LegacyDocumentNo) FROM dbo.tEDIReceivableDocumentMap m WHERE m.SourceCompany=N'QC Styropackaging Corporation' AND m.SourceDocType=CASE q.SourceType WHEN 'OR' THEN 'LIVE:Payment Entry' WHEN 'DM' THEN 'LIVE:Journal Entry' ELSE 'LIVE:Sales Invoice' END AND m.SourceDocumentNo=q.DocumentNo COLLATE DATABASE_DEFAULT AND m.LegacyDocType=q.SourceType AND (q.SourceType='SR' OR m.SourceDetailKey='')) END MappedNo,
CASE WHEN SourceStatus=2 THEN CASE SourceType WHEN 'OR' THEN 10 WHEN 'CM' THEN 11 WHEN 'SR' THEN 12 WHEN 'SI' THEN 13 WHEN 'DR' THEN 14 WHEN 'SO' THEN 15 ELSE 19 END ELSE CASE SourceType WHEN 'SO' THEN 20 WHEN 'DR' THEN 21 WHEN 'SI' THEN 22 WHEN 'CM' THEN 23 WHEN 'SR' THEN 24 WHEN 'OR' THEN 25 WHEN 'DM' THEN 26 ELSE 29 END END SequenceNo
INTO #work FROM #q q;

SELECT w.*,t.Status TrackingStatus,t.LastAction,t.LastSyncDate,
CASE w.SourceType WHEN 'SO' THEN (SELECT COUNT(*) FROM dbo.tSalesOrderHed h WHERE h.cSONo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'DR' THEN (SELECT COUNT(*) FROM dbo.tDRHed h WHERE h.cDRNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'SI' THEN (SELECT COUNT(*) FROM dbo.tSIHed h WHERE h.cSINo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'OR' THEN (SELECT COUNT(*) FROM dbo.tORHed h WHERE h.cORNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'CM' THEN (SELECT COUNT(*) FROM dbo.tDMCMHed h WHERE h.cMemoNo=w.MappedNo COLLATE DATABASE_DEFAULT AND h.cMemoType='CM')
WHEN 'DM' THEN (SELECT COUNT(*) FROM dbo.tDMCMHed h WHERE h.cMemoNo=w.MappedNo COLLATE DATABASE_DEFAULT AND h.cMemoType='DM')
WHEN 'SR' THEN (SELECT COUNT(*) FROM dbo.tSaleRetHed h WHERE h.cSRNo=w.MappedNo COLLATE DATABASE_DEFAULT) END LegacyHeaders,
CASE w.SourceType WHEN 'SO' THEN (SELECT MAX(h.cstatus) FROM dbo.tSalesOrderHed h WHERE h.cSONo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'DR' THEN (SELECT MAX(h.cstatus) FROM dbo.tDRHed h WHERE h.cDRNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'SI' THEN (SELECT MAX(h.cstatus) FROM dbo.tSIHed h WHERE h.cSINo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'OR' THEN (SELECT MAX(h.cstatus) FROM dbo.tORHed h WHERE h.cORNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'CM' THEN (SELECT MAX(h.cstatus) FROM dbo.tDMCMHed h WHERE h.cMemoNo=w.MappedNo COLLATE DATABASE_DEFAULT AND h.cMemoType='CM')
WHEN 'DM' THEN (SELECT MAX(h.cstatus) FROM dbo.tDMCMHed h WHERE h.cMemoNo=w.MappedNo COLLATE DATABASE_DEFAULT AND h.cMemoType='DM')
WHEN 'SR' THEN (SELECT MAX(h.cstatus) FROM dbo.tSaleRetHed h WHERE h.cSRNo=w.MappedNo COLLATE DATABASE_DEFAULT) END LegacyStatus,
CASE w.SourceType WHEN 'SO' THEN (SELECT SUM(h.ntotalamt) FROM dbo.tSalesOrderHed h WHERE h.cSONo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'DR' THEN (SELECT SUM(d.ntotalamt) FROM dbo.tDRDet d WHERE d.cDRNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'SI' THEN (SELECT SUM(h.nSIAmt) FROM dbo.tSIHed h WHERE h.cSINo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'OR' THEN (SELECT SUM(d.nAmt) FROM dbo.tORDet d WHERE d.cORNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'CM' THEN (SELECT SUM(h.nTotalAmt) FROM dbo.tDMCMHed h WHERE h.cMemoNo=w.MappedNo COLLATE DATABASE_DEFAULT AND h.cMemoType='CM')
WHEN 'DM' THEN (SELECT SUM(h.nTotalAmt) FROM dbo.tDMCMHed h WHERE h.cMemoNo=w.MappedNo COLLATE DATABASE_DEFAULT AND h.cMemoType='DM')
WHEN 'SR' THEN (SELECT SUM(h.nsramt) FROM dbo.tSaleRetHed h WHERE h.cSRNo=w.MappedNo COLLATE DATABASE_DEFAULT) END LegacyAmount,
CASE w.SourceType WHEN 'SO' THEN (SELECT COUNT(*) FROM dbo.tSalesOrderDet d WHERE d.cSONo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'DR' THEN (SELECT COUNT(*) FROM dbo.tDRDet d WHERE d.cDRNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'SI' THEN (SELECT COUNT(*) FROM dbo.tSIDet d WHERE d.cSINo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'OR' THEN (SELECT COUNT(*) FROM dbo.tORDet d WHERE d.cORNo=w.MappedNo COLLATE DATABASE_DEFAULT)
WHEN 'SR' THEN (SELECT COUNT(*) FROM dbo.tSaleRetDet d WHERE d.cSRNo=w.MappedNo COLLATE DATABASE_DEFAULT) END LegacyLines,
CASE WHEN t.SyncedSnapshot IS NOT NULL AND LEFT(t.SyncedSnapshot,CHARINDEX('|',t.SyncedSnapshot+'|')-1)=w.MappedNo COLLATE DATABASE_DEFAULT THEN 1 ELSE 0 END TraceMatches
INTO #actual FROM #work w LEFT JOIN dbo.tEDITransaction t ON t.IntegrationName=w.IntegrationName COLLATE DATABASE_DEFAULT AND t.DocumentNo=w.DocumentNo COLLATE DATABASE_DEFAULT;
SELECT a.*,CASE
WHEN SourceType IN ('RETURN_DN','JE_CREDIT') THEN 'LINKED_OR_UNSUPPORTED_DOCUMENT'
WHEN SourceStatus=0 THEN 'DRAFT'
WHEN TrackingStatus IS NULL AND SourceStatus=2 THEN 'UNTRACKED_CANCELLED'
WHEN TrackingStatus IS NULL AND LegacyHeaders>0 THEN 'UNTRACKED_COLLISION'
WHEN TrackingStatus IS NULL THEN 'NOT_TRANSFERRED'
WHEN TrackingStatus<>'Synced' THEN 'TRACKING_ERROR'
WHEN TraceMatches<>1 THEN 'OWNERSHIP_MISMATCH'
WHEN ISNULL(LegacyHeaders,0)<>1 THEN 'MISSING_OR_DUPLICATE_HEADER'
WHEN SourceStatus=2 AND UPPER(LegacyStatus)='CANCELLED' AND LastAction='CANCEL' THEN 'CANCEL_STATUS_MATCH'
WHEN SourceStatus=2 OR UPPER(LegacyStatus)='CANCELLED' OR LastAction='CANCEL' THEN 'STATUS_MISMATCH'
WHEN SourceStatus<>1 THEN 'SOURCE_STATUS_REVIEW'
WHEN NOT ((SourceType='SO' AND LegacyStatus IN ('APPROVED','ACTIVE','CLOSED')) OR (SourceType='DR' AND LegacyStatus IN ('SUBMITTED','ACTIVE','W/SI')) OR (SourceType IN ('SI','OR','CM','DM','SR') AND LegacyStatus='ACTIVE')) THEN 'STATUS_MISMATCH'
WHEN SourceAmount IS NULL OR LegacyAmount IS NULL OR ABS(CASE WHEN SourceType='SO' THEN ROUND(SourceAmount,2) ELSE SourceAmount END-LegacyAmount)>.005 THEN 'TOTAL_MISMATCH'
WHEN SourceType IN ('SO','DR','SI','OR','SR') AND ISNULL(LegacyLines,-1)<>ExpectedLegacyLines THEN 'LINE_COUNT_MISMATCH'
ELSE 'HEADER_TOTAL_COUNT_MATCH' END ReconcileStatus INTO #result FROM #actual a;
SELECT SourceType,ReconcileStatus,COUNT(*) DocumentCount FROM #result GROUP BY SourceType,ReconcileStatus ORDER BY SourceType,ReconcileStatus;
SELECT SourceType,DocumentNo,SourceStatus,Modified,Warehouse,MappedNo,TrackingStatus,LastAction,LegacyHeaders,LegacyStatus,SourceAmount,LegacyAmount,SourceLines,ExpectedLegacyLines,LegacyLines,TraceMatches,ReconcileStatus FROM #result ORDER BY SequenceNo,Modified,DocumentNo;
SELECT 'READ_ONLY_RECONCILIATION' EDIAction,COUNT(*) DocumentCount,0 RepairedRows FROM #result;
END
