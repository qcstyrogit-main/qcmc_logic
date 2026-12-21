CREATE PROCEDURE dbo.sp_EDI_EG_ReconcileLiveDetails
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @DocumentType varchar(2),@SourceDocument varchar(140) AS
BEGIN
SET NOCOUNT ON;
IF DB_NAME()<>'ARIS' OR @DocumentType NOT IN ('SO','DR','SI') OR @SourceDocument IS NULL OR LEN(@SourceDocument)=0 OR @SourceDocument LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid detail reconciliation identity.',16,1); RETURN; END;
DECLARE @db nvarchar(100),@r nvarchar(max),@q nvarchar(max),@tbl varchar(40),@legacy varchar(140),@integration varchar(50),@owner bit,@headers int;
SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
SET @tbl=CASE @DocumentType WHEN 'SO' THEN 'Sales Order' WHEN 'DR' THEN 'Delivery Note' ELSE 'Sales Invoice' END;
SET @integration=CASE @DocumentType WHEN 'SO' THEN 'SalesOrder_QC_LIVE' WHEN 'DR' THEN 'DeliveryNote_QC_LIVE' ELSE 'SalesInvoice_QC_LIVE' END;
CREATE TABLE #h(legacy varchar(140),ds int);
SET @r=N'SELECT '+CASE @DocumentType WHEN 'SO' THEN 'name' WHEN 'DR' THEN 'custom_dr_number' ELSE 'custom_invoice_number' END+N',docstatus FROM '+@db+N'tab'+@tbl+NCHAR(96)+N' WHERE name='''+@SourceDocument+''' AND company=''QC Styropackaging Corporation'''+CASE WHEN @DocumentType='SO' THEN '' ELSE ' AND is_return=0' END;
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #h EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)<>1 OR EXISTS(SELECT 1 FROM #h WHERE ds<>1 OR ISNULL(LEN(legacy),0) NOT BETWEEN 1 AND 10) BEGIN RAISERROR('Unique submitted non-return source with valid legacy number required.',16,1); RETURN; END;
SELECT @legacy=legacy FROM #h;
SET @owner=0;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo=@SourceDocument AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@legacy) SET @owner=1;
SELECT @headers=CASE @DocumentType WHEN 'SO' THEN (SELECT COUNT(*) FROM dbo.tSalesOrderHed WHERE cSONo=@legacy) WHEN 'DR' THEN (SELECT COUNT(*) FROM dbo.tDRHed WHERE cDRNo=@legacy) ELSE (SELECT COUNT(*) FROM dbo.tSIHed WHERE cSINo=@legacy) END;
CREATE TABLE #raw(item varchar(140) COLLATE DATABASE_DEFAULT,lot varchar(140) COLLATE DATABASE_DEFAULT,uom varchar(140) COLLATE DATABASE_DEFAULT,qty decimal(28,9),rate decimal(28,12),amt decimal(28,9),stockuom varchar(140),stockqty decimal(28,9),factor decimal(28,9));
SET @r=N'SELECT i.item_code,'+CASE WHEN @DocumentType='DR' THEN 'COALESCE(NULLIF(i.custom_lot_number,''''),NULLIF(i.batch_no,''''),''-'')' ELSE '''-''' END+N',i.uom,i.qty,i.rate,i.amount,i.stock_uom,i.stock_qty,i.conversion_factor FROM '+@db+N'tab'+@tbl+N' Item'+NCHAR(96)+N' i WHERE i.parent='''+@SourceDocument+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #raw EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #raw r WHERE r.factor IS NULL OR r.factor<=0 OR r.stockqty IS NULL OR r.qty IS NULL OR r.rate IS NULL OR r.amt IS NULL OR ABS(r.qty*r.factor-r.stockqty)>0.000001 OR NULLIF(RTRIM(r.stockuom),'') IS NULL OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=r.item AND m.cstatus<>'INACTIVE' AND NULLIF(RTRIM(m.cunit),'') IS NOT NULL)<>1) BEGIN RAISERROR('Invalid stock conversion or master unit.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #raw r JOIN dbo.tfgmastfile m ON m.cProdCode=r.item AND m.cstatus<>'INACTIVE' WHERE UPPER(RTRIM(r.stockuom)) COLLATE DATABASE_DEFAULT<>UPPER(RTRIM(m.cunit)) AND NOT (UPPER(RTRIM(r.stockuom)) IN ('PC','PCS') AND UPPER(RTRIM(m.cunit)) IN ('PC','PCS')) AND NOT (UPPER(RTRIM(r.stockuom)) IN ('PCK','PKS') AND UPPER(RTRIM(m.cunit)) IN ('PCK','PKS')) AND NOT (UPPER(RTRIM(r.stockuom)) IN ('KG','KGS') AND UPPER(RTRIM(m.cunit)) IN ('KG','KGS'))) BEGIN RAISERROR('Stock unit compatibility review required.',16,1); RETURN; END;
UPDATE r SET qty=r.stockqty,rate=r.rate/NULLIF(r.factor,0),uom=RTRIM(m.cunit) FROM #raw r JOIN dbo.tfgmastfile m ON m.cProdCode=r.item AND m.cstatus<>'INACTIVE';
IF NOT EXISTS(SELECT 1 FROM #raw) OR EXISTS(SELECT 1 FROM #raw WHERE item IS NULL OR qty IS NULL OR rate IS NULL OR amt IS NULL OR uom IS NULL) BEGIN RAISERROR('Missing or incomplete source details.',16,1); RETURN; END;
SELECT item,lot,MIN(uom) uom,SUM(qty) qty,MIN(rate) rate,CASE WHEN @DocumentType='SO' THEN ROUND(SUM(amt),2) ELSE SUM(amt) END amt,COUNT(*) RawLines,CASE WHEN MIN(rate)<>MAX(rate) OR MIN(uom)<>MAX(uom) THEN 1 ELSE 0 END MixedSource INTO #expected FROM #raw GROUP BY item,lot;
CREATE TABLE #legacy(item varchar(140) COLLATE DATABASE_DEFAULT,lot varchar(140) COLLATE DATABASE_DEFAULT,uom varchar(140) COLLATE DATABASE_DEFAULT,qty decimal(28,9),rate decimal(28,12),amt decimal(28,9),loc varchar(140) COLLATE DATABASE_DEFAULT);
IF @DocumentType='SO' INSERT #legacy SELECT RTRIM(cprodcode),'-',RTRIM(cunit),nqtyord,nsrp,ntotal,'-' FROM dbo.tSalesOrderDet WHERE cSONo=@legacy;
IF @DocumentType='DR' INSERT #legacy SELECT RTRIM(cProdCode),ISNULL(NULLIF(RTRIM(cLotnumber),''),'-'),RTRIM(cUnit),nqty,nprice,ntotalamt,ISNULL(NULLIF(RTRIM(cloccode),''),'-') FROM dbo.tDRDet WHERE cDRNo=@legacy;
IF @DocumentType='SI' INSERT #legacy SELECT RTRIM(cprodcode),'-',RTRIM(cunit),nqty,nsrp,ntotal,'-' FROM dbo.tSIDet WHERE cSINo=@legacy;
SELECT item,lot,MIN(uom) uom,SUM(qty) qty,MIN(rate) rate,SUM(amt) amt,COUNT(*) LegacyLines,CASE WHEN MIN(rate)<>MAX(rate) OR MIN(uom)<>MAX(uom) OR COUNT(*)<>1 OR MIN(loc)<>'-' OR MAX(loc)<>'-' THEN 1 ELSE 0 END LegacyKeyReview INTO #actual FROM #legacy GROUP BY item,lot;
SELECT COALESCE(e.item,a.item) ItemCode,COALESCE(e.lot,a.lot) Lot,e.RawLines,a.LegacyLines,e.qty ExpectedQty,a.qty LegacyQty,e.uom ExpectedUnit,a.uom LegacyUnit,e.rate ExpectedRate,a.rate LegacyRate,e.amt ExpectedAmount,a.amt LegacyAmount,
CASE WHEN e.item IS NULL THEN 'EXTRA_LEGACY_ITEM' WHEN e.MixedSource=1 THEN 'MIXED_SOURCE_REVIEW' WHEN a.item IS NULL THEN 'MISSING_LEGACY_ITEM' WHEN a.LegacyKeyReview=1 THEN 'LEGACY_KEY_REVIEW' WHEN e.qty<>a.qty THEN 'QTY_MISMATCH' WHEN e.uom<>a.uom THEN 'UNIT_MISMATCH' WHEN e.rate<>a.rate THEN 'RATE_MISMATCH' WHEN ABS(e.amt-a.amt)>.005 THEN 'AMOUNT_MISMATCH' ELSE 'DETAIL_MATCH' END DetailStatus
INTO #result FROM #expected e FULL OUTER JOIN #actual a ON e.item=a.item AND e.lot=a.lot;
SELECT @DocumentType DocumentType,@SourceDocument SourceDocument,@legacy LegacyNumber,@headers LegacyHeaders,@owner TrackedOwner,CASE WHEN @headers=0 THEN 'NOT_TRANSFERRED' WHEN @headers<>1 THEN 'HEADER_REVIEW' WHEN @owner=0 THEN 'UNTRACKED_COMPARISON_ONLY' WHEN EXISTS(SELECT 1 FROM #result WHERE DetailStatus<>'DETAIL_MATCH') THEN 'DETAIL_REVIEW' ELSE 'TRACKED_DETAIL_MATCH' END EDIAction;
SELECT DetailStatus,COUNT(*) ItemGroups FROM #result GROUP BY DetailStatus ORDER BY DetailStatus;
SELECT * FROM #result ORDER BY ItemCode,Lot;
END