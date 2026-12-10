CREATE PROCEDURE dbo.sp_EDI_PreviewWarehouseRouteEvidence @FromDate datetime,@ToDate datetime AS
BEGIN
 SET NOCOUNT ON;
 IF DB_NAME()<>'ARIS' OR @FromDate IS NULL OR @ToDate IS NULL OR @FromDate>=@ToDate OR DATEDIFF(day,@FromDate,@ToDate)>90 BEGIN RAISERROR('Specify a bounded date range, maximum 90 days.',16,1); RETURN; END;
 DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@f varchar(10),@t varchar(10);
 SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
 SET @f=CONVERT(varchar(10),@FromDate,120); SET @t=CONVERT(varchar(10),@ToDate,120);
 CREATE TABLE #s(doc varchar(140),source_wh varchar(140),si varchar(140),dr varchar(140),cust varchar(140),dt datetime,gross decimal(28,9));
 SET @r=N'SELECT s.name,s.set_warehouse,s.custom_invoice_number,s.custom_delivery_number,c.custom_legacy_qc_code,s.posting_date,s.grand_total FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' s JOIN '+@db+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.company=''QC Styropackaging Corporation'' AND s.docstatus=1 AND s.is_return=0 AND s.posting_date>='''+@f+''' AND s.posting_date<'''+@t+''' AND IFNULL(s.custom_invoice_number,'''')<>'''' AND IFNULL(s.custom_delivery_number,'''')<>''''';
 SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #s EXEC sp_executesql @q;
 SELECT s.doc,s.source_wh,h.cWHCode LegacyWarehouse INTO #matched FROM #s s JOIN dbo.tSIHed h ON h.cSINo=s.si COLLATE DATABASE_DEFAULT AND h.cDRNo=s.dr COLLATE DATABASE_DEFAULT AND h.cCustCode=s.cust COLLATE DATABASE_DEFAULT AND h.dSIDate=s.dt AND ABS(h.nSIAmt-s.gross)<.005 AND h.cstatus='ACTIVE';
 SELECT source_wh,LegacyWarehouse,COUNT(*) MatchingRows,COUNT(DISTINCT doc) MatchingDocuments FROM #matched GROUP BY source_wh,LegacyWarehouse ORDER BY source_wh,LegacyWarehouse;
 SELECT s.source_wh,COUNT(*) SourceInvoices,SUM(CASE WHEN x.cnt=1 THEN 1 ELSE 0 END) UniqueExactMatches,SUM(CASE WHEN x.cnt=0 THEN 1 ELSE 0 END) NoExactMatch,SUM(CASE WHEN x.cnt>1 THEN 1 ELSE 0 END) AmbiguousMatches FROM #s s CROSS APPLY(SELECT COUNT(*) cnt FROM #matched m WHERE m.doc=s.doc)x GROUP BY s.source_wh ORDER BY s.source_wh;
 SELECT 'ROUTE_EVIDENCE_ONLY' EDIAction,0 SettingsChanged;
END
