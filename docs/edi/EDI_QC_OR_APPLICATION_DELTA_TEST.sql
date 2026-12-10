CREATE PROCEDURE dbo.sp_EDI_TestORApplicationDelta AS
BEGIN
SET NOCOUNT ON;
CREATE TABLE #old(doc varchar(10) PRIMARY KEY,amt decimal(18,2));
CREATE TABLE #new(doc varchar(10) PRIMARY KEY,amt decimal(18,2));
INSERT #old VALUES('A',40000),('B',35000),('C',25000);
INSERT #new VALUES('A',40000),('C',20000),('D',40000);
SELECT COALESCE(o.doc,n.doc) doc,o.amt oldamt,n.amt newamt,CASE WHEN o.doc IS NULL THEN 'INSERT' WHEN n.doc IS NULL THEN 'UNAPPLY' WHEN n.amt<>o.amt THEN 'UPDATE' ELSE 'SKIP' END action INTO #delta FROM #old o FULL OUTER JOIN #new n ON o.doc=n.doc;
IF (SELECT COUNT(*) FROM #delta)<>4 OR NOT EXISTS(SELECT 1 FROM #delta WHERE doc='A' AND action='SKIP') OR NOT EXISTS(SELECT 1 FROM #delta WHERE doc='B' AND action='UNAPPLY') OR NOT EXISTS(SELECT 1 FROM #delta WHERE doc='C' AND action='UPDATE') OR NOT EXISTS(SELECT 1 FROM #delta WHERE doc='D' AND action='INSERT') RAISERROR('Delta test failed',16,1);
SELECT * FROM #delta ORDER BY doc;
SELECT 'PASS_TEMP_TABLE_DELTA_ONLY' Result;
END