ALTER PROCEDURE dbo.sp_EDI_ReconcileSODelivery @SalesOrder varchar(10)
AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI WHERE cSONo=@SalesOrder) RETURN;
IF EXISTS(SELECT cprodcode FROM dbo.tSalesOrderDet_EDI WHERE cSONo=@SalesOrder GROUP BY cprodcode HAVING COUNT(*)>1)
BEGIN RAISERROR('Duplicate SO product',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM dbo.tDRHed_EDI h JOIN dbo.tDRDet_EDI d ON h.cDRNo=d.cDRNo WHERE h.cSONo=@SalesOrder AND h.cstatus IN ('SUBMITTED','ACTIVE') AND NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDet_EDI s WHERE s.cSONo=@SalesOrder AND s.cprodcode=d.cProdCode AND s.cunit=d.cUnit))
BEGIN RAISERROR('Staging DR item or unit missing from SO',16,1); RETURN; END;
-- Aggregate independently to prevent multiplication across DR and SR rows.
SELECT h.cDRNo,d.cProdCode,d.cUnit,CAST(SUM(d.nqty) AS decimal(28,2)) AS DeliveredQty
INTO #DRQty FROM dbo.tDRHed_EDI h JOIN dbo.tDRDet_EDI d ON h.cDRNo=d.cDRNo
WHERE h.cSONo=@SalesOrder AND h.cstatus IN ('SUBMITTED','ACTIVE')
GROUP BY h.cDRNo,d.cProdCode,d.cUnit;
IF EXISTS(SELECT 1 FROM dbo.tSaleRetHed_EDI r JOIN dbo.tDRHed_EDI h ON h.cDRNo=r.DRNo WHERE h.cSONo=@SalesOrder AND r.cstatus='ACTIVE' AND h.cstatus NOT IN ('SUBMITTED','ACTIVE'))
BEGIN RAISERROR('Active staged return references inactive DR',16,1); RETURN; END;
SELECT r.DRNo,d.cProdcode,d.cUnit,CAST(SUM(d.nQty) AS decimal(28,2)) AS ReturnedQty
INTO #SRQty FROM dbo.tSaleRetHed_EDI r JOIN dbo.tSaleRetDet_EDI d ON d.cSRNo=r.cSRNo
JOIN dbo.tDRHed_EDI h ON h.cDRNo=r.DRNo
WHERE h.cSONo=@SalesOrder AND r.cstatus='ACTIVE'
GROUP BY r.DRNo,d.cProdcode,d.cUnit;
IF EXISTS(SELECT 1 FROM #SRQty r LEFT JOIN #DRQty d ON d.cDRNo=r.DRNo AND d.cProdCode=r.cProdcode AND d.cUnit=r.cUnit WHERE d.cDRNo IS NULL OR r.ReturnedQty<=0 OR r.ReturnedQty>d.DeliveredQty)
BEGIN RAISERROR('Staging SR item, unit or quantity inconsistent with original DR',16,1); RETURN; END;
SELECT d.cProdCode,d.cUnit,CAST(SUM(d.DeliveredQty-ISNULL(r.ReturnedQty,0)) AS decimal(28,2)) AS NetDeliveredQty
INTO #NetQty FROM #DRQty d LEFT JOIN #SRQty r ON r.DRNo=d.cDRNo AND r.cProdcode=d.cProdCode AND r.cUnit=d.cUnit
GROUP BY d.cProdCode,d.cUnit;
IF EXISTS(SELECT 1 FROM dbo.tSalesOrderDet_EDI s JOIN #NetQty n ON n.cProdCode=s.cprodcode AND n.cUnit=s.cunit WHERE s.cSONo=@SalesOrder AND (n.NetDeliveredQty<0 OR n.NetDeliveredQty>s.nqtyord))
BEGIN RAISERROR('Net staging delivery exceeds SO quantity or is negative',16,1); RETURN; END;
UPDATE s SET nqtydel=ISNULL(n.NetDeliveredQty,0)
FROM dbo.tSalesOrderDet_EDI s LEFT JOIN #NetQty n ON n.cProdCode=s.cprodcode AND n.cUnit=s.cunit
WHERE s.cSONo=@SalesOrder AND ISNULL(s.nqtydel,0)<>ISNULL(n.NetDeliveredQty,0);
END;
