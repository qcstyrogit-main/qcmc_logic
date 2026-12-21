CREATE PROCEDURE dbo.sp_EDI_EG_SalesOrder_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */

 @SalesOrder varchar(40),
 @LegacyWarehouse varchar(10)='MULTI',
 @LegacyLocation varchar(10)='H',
 @Post bit=0
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 IF @SalesOrder IS NULL OR LEN(@SalesOrder)>10 OR LEN(@SalesOrder)=0 OR @SalesOrder LIKE '%[^0-9A-Za-z-]%' OR NULLIF(RTRIM(@LegacyWarehouse),'') IS NULL OR NULLIF(RTRIM(@LegacyLocation),'') IS NULL
 BEGIN RAISERROR('Valid SO number, legacy warehouse and location required.',16,1); RETURN; END;
 CREATE TABLE #H (so varchar(140),company varchar(140),customer varchar(140),custcode varchar(140),so_date datetime,due_date datetime,currency varchar(20),exrate decimal(28,9),total decimal(28,9),grand decimal(28,9),tax decimal(28,9),discount decimal(28,9),status varchar(140),workflow varchar(140),docstatus int,created datetime,modified datetime,po varchar(140),wh varchar(140),manager varchar(140),address varchar(1000),ship varchar(2000),instruction_hex1 varchar(4000),instruction_hex2 varchar(4000),instruction_bytes int,terms_count int,terms_days int,approved_at datetime,cancelled_at datetime);
 CREATE TABLE #D (line_id varchar(140),item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),delivered decimal(28,9),rate decimal(28,12),amount decimal(28,9),due_date datetime,warehouse varchar(140),idx int,edi_stock_uom varchar(140),edi_stock_qty decimal(28,9),edi_factor decimal(28,9));
 CREATE TABLE #S (schedule_id varchar(140),line_id varchar(140),item varchar(140),due_date datetime,qty decimal(28,9),orig_qty decimal(28,9),orig_date datetime,created datetime,history varchar(140),confirmation varchar(140),final_qty decimal(28,9));
 DECLARE @remote nvarchar(max), @cmd nvarchar(max);
 SET @remote=N'SELECT s.name,s.company,s.customer,c.custom_legacy_mc_code,s.transaction_date,s.delivery_date,s.currency,s.conversion_rate,s.total,s.grand_total,s.total_taxes_and_charges,s.discount_amount,s.status,s.workflow_state,s.docstatus,s.creation,s.modified,s.po_no,s.set_warehouse,s.custom_account_manager,CAST(LEFT(COALESCE(s.address_display,''''),1000) AS CHAR(1000)),CAST(LEFT(COALESCE(s.shipping_address,''''),2000) AS CHAR(2000)),HEX(SUBSTRING(CAST(CONVERT(COALESCE(s.custom_other_instruction,'''') USING utf16le) AS BINARY),1,2000)),HEX(SUBSTRING(CAST(CONVERT(COALESCE(s.custom_other_instruction,'''') USING utf16le) AS BINARY),2001,2000)),LENGTH(CONVERT(COALESCE(s.custom_other_instruction,'''') USING utf16le)),(SELECT COUNT(*) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=s.name AND p.parenttype=''Sales Order''),(SELECT MAX(p.credit_days) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=s.name AND p.parenttype=''Sales Order''),(SELECT MIN(v.creation) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabVersion'+NCHAR(96)+N' v WHERE v.ref_doctype=''Sales Order'' AND v.docname=s.name AND JSON_CONTAINS(JSON_EXTRACT(CASE WHEN JSON_VALID(v.data)=1 THEN v.data ELSE ''{}'' END,''$.changed''),JSON_ARRAY(''docstatus'',0,1))=1),(SELECT MIN(v.creation) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabVersion'+NCHAR(96)+N' v WHERE v.ref_doctype=''Sales Order'' AND v.docname=s.name AND JSON_CONTAINS(JSON_EXTRACT(CASE WHEN JSON_VALID(v.data)=1 THEN v.data ELSE ''{}'' END,''$.changed''),JSON_ARRAY(''docstatus'',1,2))=1) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Order'+NCHAR(96)+N' s LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@SalesOrder+'''';
 SET @cmd=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@remote,'''','''''')+N''')';
 INSERT #H EXEC sp_executesql @cmd;
 SET @remote=N'SELECT name,item_code,CAST(LEFT(item_name,500) AS CHAR(500)),uom,qty,delivered_qty,rate,amount,delivery_date,warehouse,idx,stock_uom,stock_qty,conversion_factor FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Order Item'+NCHAR(96)+N' WHERE parenttype=''Sales Order'' AND parent='''+@SalesOrder+''' ORDER BY idx';
 SET @cmd=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@remote,'''','''''')+N''')';
 INSERT #D EXEC sp_executesql @cmd;
 SET @remote=N'SELECT name,sales_order_item,item_code,delivery_date,current_total,original_qty,original_delivery_date,creation,history_status,confirmation_status,final_qty FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSO Delivery Schedule'+NCHAR(96)+N' WHERE sales_order='''+@SalesOrder+''' AND docstatus<>2';
 SET @cmd=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@remote,'''','''''')+N''')';
 INSERT #S EXEC sp_executesql @cmd;
-- EDI stock-unit normalization before legacy validation and consolidation.
IF EXISTS(SELECT 1 FROM #D d WHERE d.edi_factor IS NULL OR d.edi_factor<=0 OR d.edi_stock_qty IS NULL OR d.qty IS NULL OR NULLIF(LTRIM(RTRIM(d.edi_stock_uom)),'') IS NULL OR NULLIF(LTRIM(RTRIM(d.uom)),'') IS NULL OR d.rate IS NULL OR d.amount IS NULL OR d.qty<=0 OR d.edi_stock_qty<=0 OR ABS(d.qty*d.edi_factor-d.edi_stock_qty)>0.000001 OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' AND NULLIF(RTRIM(m.cunit),'') IS NOT NULL)=0 OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE')<>1) BEGIN RAISERROR('Invalid stock conversion or legacy item unit mapping.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #S s WHERE (SELECT COUNT(*) FROM #D d WHERE d.line_id=s.line_id AND d.item=s.item)<>1) BEGIN RAISERROR('Invalid schedule conversion reference.',16,1); RETURN; END;
UPDATE s SET qty=s.qty*d.edi_factor,orig_qty=s.orig_qty*d.edi_factor,final_qty=s.final_qty*d.edi_factor FROM #S s JOIN #D d ON d.line_id=s.line_id AND d.item=s.item;
IF EXISTS(SELECT 1 FROM #D d JOIN dbo.tfgmastfile m ON m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' WHERE UPPER(RTRIM(d.edi_stock_uom)) COLLATE DATABASE_DEFAULT<>UPPER(RTRIM(m.cunit)) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('PC','PCS') AND UPPER(RTRIM(m.cunit)) IN ('PC','PCS')) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('PCK','PKS') AND UPPER(RTRIM(m.cunit)) IN ('PCK','PKS')) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('KG','KGS') AND UPPER(RTRIM(m.cunit)) IN ('KG','KGS'))) BEGIN RAISERROR('ERP Stock UOM and legacy master unit differ; review required.',16,1); RETURN; END;
UPDATE d SET uom=RTRIM(m.cunit),qty=d.edi_stock_qty,rate=d.rate/NULLIF(d.edi_factor,0),delivered=d.delivered*d.edi_factor FROM #D d JOIN dbo.tfgmastfile m ON m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE';
ALTER TABLE #D DROP COLUMN edi_stock_uom,edi_stock_qty,edi_factor;

 IF (SELECT COUNT(*) FROM #H)<>1 OR NOT EXISTS(SELECT 1 FROM #D)
 BEGIN RAISERROR('Source header or items missing.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #H WHERE company<>'Multiplast Corporation' OR docstatus<>1 OR status NOT IN ('To Deliver and Bill','To Deliver','To Bill','Completed') OR currency<>'PHP' OR ISNULL(tax,0)<>0 OR ISNULL(discount,0)<>0 OR ABS(grand-total)>0.005 OR terms_count<>1 OR terms_days IS NULL OR LEN(ISNULL(custcode,'')) NOT BETWEEN 1 AND 5 OR LEN(ISNULL(po,''))>20)
 BEGIN RAISERROR('Pilot supports submitted MC PHP orders with one payment term, no separate tax/discount and valid legacy codes.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D WHERE LEN(ISNULL(item,'')) NOT BETWEEN 1 AND 10 OR LEN(ISNULL(uom,'')) NOT BETWEEN 1 AND 6 OR due_date IS NULL OR qty<=0  OR ABS(qty-ROUND(qty,2))>0.00000001 OR ABS(qty*rate-amount)>0.01)

 BEGIN RAISERROR('Unsupported duplicate item, quantity, price, delivery or code in pilot.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #H WHERE ABS(grand-(SELECT SUM(amount) FROM #D))>0.005)
 BEGIN RAISERROR('Header and detail totals do not reconcile.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #S WHERE history IS NULL OR history<>'Verified' OR due_date IS NULL OR qty<0 OR orig_qty<0 OR ABS(qty-ROUND(qty,2))>0.00000001 OR ABS(orig_qty-ROUND(orig_qty,0))>0.00000001 OR NOT EXISTS(SELECT 1 FROM #D d WHERE d.line_id=#S.line_id AND d.item=#S.item))
 BEGIN RAISERROR('Schedule history, linkage or quantities unsupported.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D d WHERE EXISTS(SELECT 1 FROM #S s WHERE s.line_id=d.line_id) AND ABS(d.qty-(SELECT SUM(s.qty) FROM #S s WHERE s.line_id=d.line_id))>0.005)
 BEGIN RAISERROR('Schedule quantities differ from SO item quantities.',16,1); RETURN; END;
 DECLARE @sm char(2),@matches int;
 SELECT @sm=MAX(m.cSMcode),@matches=COUNT(*) FROM dbo.MCustomer m JOIN #H h ON m.cCustCode=h.custcode COLLATE SQL_Latin1_General_CP1_CI_AS;
 IF @matches<>1 OR NULLIF(RTRIM(@sm),'') IS NULL OR NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMcode=@sm)
 BEGIN RAISERROR('Legacy customer or salesperson mapping missing or ambiguous.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #H WHERE (instruction_bytes IS NULL OR instruction_bytes>4000 OR instruction_bytes<0 OR instruction_bytes%2<>0 OR ISNULL(DATALENGTH(instruction_hex1),0)+ISNULL(DATALENGTH(instruction_hex2),0)<>instruction_bytes*2)) BEGIN RAISERROR('Other Instruction exceeds nvarchar(2000) capacity or source encoding is incomplete.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #H WHERE approved_at IS NULL) BEGIN RAISERROR('Recorded Sales Order submission event missing; review required.',16,1); RETURN; END;

 DECLARE @soRouteSource varchar(140),@soDestinationCode varchar(5);
 SELECT @soRouteSource=wh FROM #H;
 EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@soRouteSource,@LegacyWarehouse=@soDestinationCode OUTPUT;
 IF @LegacyWarehouse<>'MULTI' OR @LegacyLocation<>'H' OR @soDestinationCode IS NULL OR EXISTS(SELECT 1 FROM #H WHERE ISNULL(wh,'') NOT IN ('FG - MC1','FG - Bacolod - MC','FG - CDO - MC','FG - Cebu - MC','FG - Davao - MC','FG - Iloilo - MC','FG - La Union - MC','FG - Laguna - MC','FG - Pampanga - MC','FG - Quezon - MC','FG - Zamboanga - MC'))
 BEGIN RAISERROR('Unsupported MC SO source warehouse or default mapping MULTI/H.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D WHERE NOT EXISTS(SELECT 1 FROM dbo.tFGMastFile m WHERE m.cProdCode=#D.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE'))
 BEGIN RAISERROR('Legacy item missing or inactive.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D GROUP BY idx HAVING COUNT(*)>1) OR EXISTS(SELECT 1 FROM #D WHERE idx IS NULL OR idx<=0 OR ISNULL(warehouse,'')<>@soRouteSource) BEGIN RAISERROR('Invalid item row or source warehouse mismatch.',16,1); RETURN; END;
 DECLARE @edi_instruction nvarchar(2000);
 SELECT @edi_instruction=CONVERT(nvarchar(2000),CONVERT(varbinary(4000),ISNULL(instruction_hex1,'')+ISNULL(instruction_hex2,''),2)) FROM #H;

 -- Validate raw ERPNext lines before consolidating by native item key.
 IF @Post IS NULL OR @@TRANCOUNT<>0 OR EXISTS(SELECT 1 FROM #D GROUP BY idx HAVING COUNT(*)<>1) OR EXISTS(SELECT 1 FROM #D GROUP BY line_id HAVING COUNT(*)<>1) OR EXISTS(SELECT 1 FROM #D d CROSS JOIN #H h WHERE ISNULL(d.warehouse,'')<>h.wh OR d.idx IS NULL OR d.idx<=0 OR ISNULL(d.line_id,'')='') BEGIN RAISERROR('Invalid raw SO item identity.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D GROUP BY item COLLATE DATABASE_DEFAULT HAVING MIN(uom)<>MAX(uom) OR MIN(rate)<>MAX(rate)) BEGIN RAISERROR('Same-item lines have different unit or price; explicit mapping required.',16,1); RETURN; END;
 SELECT * INTO #RawSOItems FROM #D;
 SELECT item,due_date,qty,orig_qty,orig_date,created INTO #RawWanted FROM (
 SELECT item,due_date,qty,orig_qty,orig_date,created FROM #S WHERE qty>0
 UNION ALL SELECT d.item,d.due_date,d.qty,0,NULL,h.created FROM #RawSOItems d CROSS JOIN #H h WHERE NOT EXISTS(SELECT 1 FROM #S s WHERE s.line_id=d.line_id)
 ) x;
 IF EXISTS(SELECT 1 FROM #RawWanted GROUP BY item COLLATE DATABASE_DEFAULT,due_date HAVING COUNT(DISTINCT orig_date)>1) BEGIN RAISERROR('Mixed original delivery dates in consolidated schedule require mapping review.',16,1); RETURN; END;
 SELECT IDENTITY(int,1,1) AS rownum,item,due_date,qty,orig_qty,orig_date,created INTO #Wanted FROM (
 SELECT item COLLATE DATABASE_DEFAULT item,due_date,SUM(qty) qty,SUM(orig_qty) orig_qty,MIN(orig_date) orig_date,MIN(created) created FROM #RawWanted GROUP BY item COLLATE DATABASE_DEFAULT,due_date
 ) g;
 DELETE FROM #D;
 INSERT #D(line_id,item,descr,uom,qty,delivered,rate,amount,due_date,warehouse,idx)
 SELECT MIN(line_id),item COLLATE DATABASE_DEFAULT,MIN(descr),MIN(uom),SUM(qty),SUM(delivered),MIN(rate),ROUND(SUM(amount),2),MIN(due_date),MIN(warehouse),ROW_NUMBER() OVER(ORDER BY MIN(idx),item COLLATE DATABASE_DEFAULT) FROM #RawSOItems GROUP BY item COLLATE DATABASE_DEFAULT;
 IF (SELECT SUM(amount) FROM #D)<>(SELECT ROUND(grand,2) FROM #H) BEGIN RAISERROR('Consolidated cent-rounded totals do not match source grand total.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D WHERE qty<>ROUND(qty,0) OR delivered<>ROUND(delivered,0) OR ABS(qty*rate-amount)>.005 OR ABS(rate)>=1000000) OR EXISTS(SELECT 1 FROM #D d WHERE ABS(d.qty-ISNULL((SELECT SUM(w.qty) FROM #Wanted w WHERE w.item=d.item COLLATE DATABASE_DEFAULT),0))>.005) BEGIN RAISERROR('Consolidated SO quantities, precision or schedules do not reconcile.',16,1); RETURN; END;
 DECLARE @integration varchar(50),@sourcewh varchar(140),@dt datetime,@ready bit,@snap nvarchar(max),@prior nvarchar(max),@lock int,@resource nvarchar(255),@action varchar(12),@prevAction varchar(12),@err nvarchar(2048);
 SET @integration='SalesOrder_MC_LIVE';
 SELECT @sourcewh=wh,@dt=so_date FROM #H;
 SET @ready=0;
 IF EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName=@integration AND Enabled=1 AND SourceWarehouse=@sourcewh AND LegacyWarehouse=@LegacyWarehouse AND CutoverDate<=@dt AND (PilotOrder IS NULL OR PilotOrder=@SalesOrder)) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
 SET @snap=@SalesOrder+'|'+CONVERT(nvarchar(max),(SELECT @LegacyWarehouse warehouse,@LegacyLocation location,@sm salesman,@edi_instruction instruction,(SELECT so_date,due_date,custcode,po,terms_days,exrate,grand,address,ship,approved_at FROM #H FOR XML RAW('header'),TYPE),(SELECT line_id,item,descr,uom,qty,rate,amount,due_date,warehouse,idx FROM #D ORDER BY idx FOR XML RAW('item'),TYPE),(SELECT item,due_date,qty,orig_qty,orig_date,created FROM #Wanted ORDER BY item,due_date FOR XML RAW('schedule'),TYPE),(SELECT * FROM #RawSOItems ORDER BY idx,line_id FOR XML RAW('source_item'),TYPE),(SELECT * FROM #S ORDER BY line_id,schedule_id FOR XML RAW('source_schedule'),TYPE) FOR XML RAW('so'),TYPE));
 SELECT @prior=SyncedSnapshot,@prevAction=LastAction FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo=@SalesOrder AND Status='Synced';
 IF @Post=0 BEGIN
 SELECT CASE WHEN @prior IS NULL AND EXISTS(SELECT 1 FROM dbo.tSalesOrderHed WHERE cSONo=@SalesOrder) THEN 'UNTRACKED_COLLISION' WHEN @prior IS NULL THEN 'INSERT_PREVIEW' WHEN @prevAction='CANCEL' THEN 'CANCELLED_REVIEW' WHEN CONVERT(varbinary(max),@prior)=CONVERT(varbinary(max),@snap) THEN 'REPLAY_PREVIEW' ELSE 'UPDATE_PREVIEW' END EDIAction,@SalesOrder SalesOrder,@sourcewh SourceWarehouse,@LegacyWarehouse LegacyWarehouse,grand Total,@ready PostingEnabled FROM #H;
 SELECT item,qty,rate,amount FROM #D; SELECT * FROM #Wanted; SELECT item,COUNT(*) SourceLines,SUM(qty) SourceQty,SUM(amount) SourceAmount FROM #RawSOItems GROUP BY item HAVING COUNT(*)>1; RETURN;
 END;
 IF @ready<>1 BEGIN RAISERROR('Live SO posting disabled or execution identity exempt.',16,1); RETURN; END;
 BEGIN TRY
 BEGIN TRANSACTION;
 SET @resource='EDI_LIVE_SAMPLE_SO_'+@SalesOrder;
 EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('SO lock unavailable.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND Enabled=1 AND SourceWarehouse=@sourcewh AND LegacyWarehouse=@LegacyWarehouse AND CutoverDate<=@dt AND (PilotOrder IS NULL OR PilotOrder=@SalesOrder)) RAISERROR('Live SO posting disabled.',16,1);
 SET @prior=NULL; SET @prevAction=NULL;
 SELECT @prior=SyncedSnapshot,@prevAction=LastAction FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND DocumentNo=@SalesOrder AND Status='Synced';
 IF @prior IS NOT NULL
 BEGIN
 IF @prevAction NOT IN ('INSERT','UPDATE') OR LEFT(@prior,CHARINDEX('|',@prior+'|')-1)<>@SalesOrder OR (SELECT COUNT(*) FROM dbo.tSalesOrderHed h WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #H s WHERE h.cSONo=@SalesOrder AND h.cCustCode=s.custcode COLLATE DATABASE_DEFAULT AND h.cSMCode=@sm AND h.DefaultWhouse=@LegacyWarehouse AND h.Location=@LegacyLocation AND h.cstatus IN ('APPROVED','ACTIVE','CLOSED') AND h.cuserid='EDI' AND h.dSODate=s.so_date AND h.dapproved=s.approved_at)<>1 RAISERROR('Tracked SO identity/status differs.',16,1);

 -- Validate existing mapped rows against the last successful source snapshot before any differential DML.
 DECLARE @oldxml nvarchar(max),@xmlhandle int;
 SET @oldxml=SUBSTRING(@prior,CHARINDEX('|',@prior)+1,LEN(@prior));
 EXEC sp_xml_preparedocument @xmlhandle OUTPUT,@oldxml;
 SELECT item,descr,uom,qty,rate,amount INTO #olditems FROM OPENXML(@xmlhandle,'/so/item',1) WITH(item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),rate decimal(28,12),amount decimal(28,9));
 SELECT item,due_date,qty,orig_qty,orig_date INTO #oldsched FROM OPENXML(@xmlhandle,'/so/schedule',1) WITH(item varchar(140),due_date datetime,qty decimal(28,9),orig_qty decimal(28,9),orig_date datetime);
 EXEC sp_xml_removedocument @xmlhandle;
 IF NOT EXISTS(SELECT 1 FROM #olditems) OR (SELECT COUNT(*) FROM dbo.tSalesOrderDet WHERE cSONo=@SalesOrder)<>(SELECT COUNT(*) FROM #olditems) OR EXISTS(SELECT 1 FROM #olditems d WHERE (SELECT COUNT(*) FROM dbo.tSalesOrderDet x WHERE x.cSONo=@SalesOrder AND x.cProdCode=d.item COLLATE DATABASE_DEFAULT AND x.cUnit=d.uom COLLATE DATABASE_DEFAULT AND x.nqtyord=d.qty AND x.nsrp=d.rate AND x.ntotal=d.amount AND RTRIM(x.cProdDesc)=RTRIM(LEFT(d.descr,60)))<>1) RAISERROR('Existing SO details differ from last EDI snapshot.',16,1);
 IF (SELECT COUNT(*) FROM dbo.tSalesOrderDetSched WHERE cSONo=@SalesOrder)<>(SELECT COUNT(*) FROM #oldsched) OR EXISTS(SELECT 1 FROM #oldsched w WHERE (SELECT COUNT(*) FROM dbo.tSalesOrderDetSched d WHERE d.cSONo=@SalesOrder AND d.cProdCode=w.item COLLATE DATABASE_DEFAULT AND d.dDelvrySched=w.due_date AND d.ndelvryqty=w.qty AND ISNULL(d.nOrigSOQty,0)=ISNULL(w.orig_qty,0) AND (d.dOrigDueDate=w.orig_date OR (d.dOrigDueDate IS NULL AND w.orig_date IS NULL)))<>1) RAISERROR('Existing schedules differ from last EDI snapshot.',16,1);
 IF EXISTS(SELECT 1 FROM #D d JOIN #olditems o ON o.item=d.item WHERE o.uom<>d.uom) RAISERROR('Changed SO item UOM requires amendment review.',16,1);
 -- Consolidated baseline follows source membership; raw original schedules remain in the snapshot.
 IF (SELECT COUNT(*) FROM dbo.tSalesOrderOtherInstruction WHERE cSONo=@SalesOrder)<>CASE WHEN DATALENGTH(@edi_instruction)>0 THEN 1 ELSE 0 END OR EXISTS(SELECT 1 FROM dbo.tSalesOrderOtherInstruction WHERE cSONo=@SalesOrder AND (CONVERT(varbinary(max),OtherInstruction)<>CONVERT(varbinary(max),@edi_instruction) OR OtherInstruction IS NULL)) RAISERROR('Changed original instruction requires review.',16,1);
 IF CONVERT(varbinary(max),@prior)=CONVERT(varbinary(max),@snap)
 BEGIN
 IF EXISTS(SELECT 1 FROM #D d JOIN dbo.tSalesOrderDet x ON x.cSONo=@SalesOrder AND x.cProdCode=d.item COLLATE DATABASE_DEFAULT WHERE x.nqtyord<>d.qty OR x.nsrp<>d.rate OR x.ntotal<>d.amount) OR EXISTS(SELECT 1 FROM #Wanted w JOIN dbo.tSalesOrderDetSched d ON d.cSONo=@SalesOrder AND d.cProdCode=w.item COLLATE DATABASE_DEFAULT AND d.dDelvrySched=w.due_date WHERE d.ndelvryqty<>w.qty) OR NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderHed h CROSS JOIN #H x WHERE h.cSONo=@SalesOrder AND ABS(h.ntotalamt-x.grand)<.005 AND h.nTerms=x.terms_days AND h.ddeldate=x.due_date AND ISNULL(RTRIM(h.cRefPONo),'')=ISNULL(RTRIM(x.po),'') AND h.nrate=x.exrate) RAISERROR('Source unchanged but live row differs.',16,1);
 COMMIT; SELECT 'SKIP' EDIAction,@SalesOrder SalesOrder; RETURN 10;
 END;
 -- Differential UPDATE of owned unfulfilled SO; native triggers own effects.
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderDet WHERE cSONo=@SalesOrder AND (ISNULL(nqtydel,0)<>0 OR ISNULL(nWTqty,0)<>0 OR dCloseSOBal IS NOT NULL)) OR EXISTS(SELECT 1 FROM dbo.tDRHed WHERE cSONo=@SalesOrder AND cstatus<>'CANCELLED') OR EXISTS(SELECT 1 FROM dbo.tSalesOrderHed WHERE cSONo=@SalesOrder AND cstatus NOT IN ('APPROVED','ACTIVE')) RAISERROR('Delivered, transferred or closed SO requires amendment review.',16,1);
 UPDATE h SET cAddress=LEFT(REPLACE(REPLACE(x.address,'<br>',' '),'<br/>',' '),100),cDelto=LEFT(REPLACE(REPLACE(x.ship,'<br>',' '),'<br/>',' '),500),nTerms=x.terms_days,ddeldate=x.due_date,cRefPONo=x.po,nrate=x.exrate,dmodidate=x.modified,cmodiby='EDI' FROM dbo.tSalesOrderHed h CROSS JOIN #H x WHERE h.cSONo=@SalesOrder;
 IF @@ROWCOUNT<>1 RAISERROR('SO header update mismatch.',16,1);

 -- Remove only disappeared schedule rows first, then their disappeared item rows. Never replace the document.
 DECLARE @oldScheduleKey int,@removedItem varchar(10);
 DECLARE removedSchedules CURSOR LOCAL FAST_FORWARD FOR SELECT d.OrderKey FROM dbo.tSalesOrderDetSched d WHERE d.cSONo=@SalesOrder AND NOT EXISTS(SELECT 1 FROM #Wanted w WHERE w.item COLLATE DATABASE_DEFAULT=d.cProdCode AND w.due_date=d.dDelvrySched) ORDER BY d.OrderKey;
 OPEN removedSchedules; FETCH NEXT FROM removedSchedules INTO @oldScheduleKey;
 WHILE @@FETCH_STATUS=0 BEGIN
 DELETE FROM dbo.tSalesOrderDetSched WHERE cSONo=@SalesOrder AND OrderKey=@oldScheduleKey;
 IF @@ROWCOUNT<>1 RAISERROR('Removed SO schedule row mismatch.',16,1);
 FETCH NEXT FROM removedSchedules INTO @oldScheduleKey;
 END; CLOSE removedSchedules; DEALLOCATE removedSchedules;
 DECLARE removedItems CURSOR LOCAL FAST_FORWARD FOR SELECT d.cProdCode FROM dbo.tSalesOrderDet d WHERE d.cSONo=@SalesOrder AND NOT EXISTS(SELECT 1 FROM #D x WHERE x.item COLLATE DATABASE_DEFAULT=d.cProdCode) ORDER BY d.cProdCode;
 OPEN removedItems; FETCH NEXT FROM removedItems INTO @removedItem;
 WHILE @@FETCH_STATUS=0 BEGIN
 DELETE FROM dbo.tSalesOrderDet WHERE cSONo=@SalesOrder AND cProdCode=@removedItem AND ISNULL(nqtydel,0)=0 AND ISNULL(nWTqty,0)=0 AND dCloseSOBal IS NULL;
 IF @@ROWCOUNT<>1 RAISERROR('Removed SO detail row mismatch.',16,1);
 FETCH NEXT FROM removedItems INTO @removedItem;
 END; CLOSE removedItems; DEALLOCATE removedItems;
 DECLARE @uitem varchar(10),@udesc varchar(60),@uqty decimal(22,2),@urate decimal(28,12),@uamt decimal(22,2),@uuom varchar(6),@udue datetime;
 DECLARE upd CURSOR LOCAL FAST_FORWARD FOR SELECT item,LEFT(descr,60),qty,rate,amount,uom,due_date FROM #D ORDER BY idx;
 OPEN upd; FETCH NEXT FROM upd INTO @uitem,@udesc,@uqty,@urate,@uamt,@uuom,@udue;
 WHILE @@FETCH_STATUS=0 BEGIN
 IF NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDet WHERE cSONo=@SalesOrder AND cProdCode=@uitem)
 INSERT dbo.tSalesOrderDet(cSONo,cprodcode,cproddesc,cunit,nqtyord,nqtydel,nsrp,ntotal,nOrigSOQty,dOrigDueDate) VALUES(@SalesOrder,@uitem,@udesc,@uuom,@uqty,0,@urate,@uamt,0,@udue);
 ELSE UPDATE dbo.tSalesOrderDet SET cProdDesc=@udesc,nqtyord=@uqty,nsrp=@urate,ntotal=@uamt WHERE cSONo=@SalesOrder AND cProdCode=@uitem AND (nqtyord<>@uqty OR nsrp<>@urate OR ntotal<>@uamt OR RTRIM(cProdDesc)<>RTRIM(@udesc));
 FETCH NEXT FROM upd INTO @uitem,@udesc,@uqty,@urate,@uamt,@uuom,@udue;
 END;
 CLOSE upd; DEALLOCATE upd;
 DECLARE @sitem varchar(10),@sdate datetime,@sqty decimal(22,2),@sorig decimal(22,2),@sorigdate datetime,@screated datetime;
 DECLARE sched CURSOR LOCAL FAST_FORWARD FOR SELECT item,due_date,qty,orig_qty,orig_date,created FROM #Wanted ORDER BY item,due_date;
 OPEN sched; FETCH NEXT FROM sched INTO @sitem,@sdate,@sqty,@sorig,@sorigdate,@screated;
 WHILE @@FETCH_STATUS=0 BEGIN
 IF NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDetSched WHERE cSONo=@SalesOrder AND cProdCode=@sitem AND dDelvrySched=@sdate)
 INSERT dbo.tSalesOrderDetSched(cSONo,cProdcode,dDelvrySched,ndelvryqty,nOrigSOQty,dOrigDueDate,dDateEntry) VALUES(@SalesOrder,@sitem,@sdate,@sqty,@sorig,@sorigdate,@screated);
 ELSE UPDATE dbo.tSalesOrderDetSched SET ndelvryqty=@sqty,nOrigSOQty=@sorig,dOrigDueDate=@sorigdate WHERE cSONo=@SalesOrder AND cProdCode=@sitem AND dDelvrySched=@sdate AND (ndelvryqty<>@sqty OR ISNULL(nOrigSOQty,0)<>ISNULL(@sorig,0) OR ISNULL(dOrigDueDate,'19000101')<>ISNULL(@sorigdate,'19000101'));
 FETCH NEXT FROM sched INTO @sitem,@sdate,@sqty,@sorig,@sorigdate,@screated;
 END;
 CLOSE sched; DEALLOCATE sched;
 SET @action='UPDATE';
 END ELSE BEGIN
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderHed WITH(UPDLOCK,HOLDLOCK) WHERE cSONo=@SalesOrder) OR EXISTS(SELECT 1 FROM dbo.tSalesOrderDet WHERE cSONo=@SalesOrder) OR EXISTS(SELECT 1 FROM dbo.tSalesOrderDetSched WHERE cSONo=@SalesOrder) OR EXISTS(SELECT 1 FROM dbo.tSalesOrderOtherInstruction WHERE cSONo=@SalesOrder) RAISERROR('Untracked live SO or orphan rows.',16,1);
 INSERT dbo.tSalesOrderHed(cSONo,dSODate,cCustCode,cAddress,cDelto,nTerms,ddeldate,cSMcode,cRefPONo,cCurrency,nrate,ntotalamt,cstatus,dentry,cuserid,dmodidate,cmodiby,Location,DefaultWhouse,dOrigDueDate,dapproved)
 SELECT so,so_date,custcode,LEFT(REPLACE(REPLACE(address,'<br>',' '),'<br/>',' '),100),LEFT(REPLACE(REPLACE(ship,'<br>',' '),'<br/>',' '),500),terms_days,due_date,@sm,po,'P',exrate,0,'APPROVED',created,'EDI',modified,'EDI',@LegacyLocation,@LegacyWarehouse,due_date,approved_at FROM #H;
 -- Single-row inserts required by legacy scalar triggers.
 DECLARE @i int,@last int;
 SELECT @i=MIN(idx),@last=MAX(idx) FROM #D;
 WHILE @i<=@last BEGIN
 INSERT dbo.tSalesOrderDet(cSONo,cprodcode,cproddesc,cunit,nqtyord,nqtydel,nsrp,ntotal,nOrigSOQty,dOrigDueDate)
 SELECT @SalesOrder,item,LEFT(descr,60),uom,qty,0,rate,amount,0,due_date FROM #D WHERE idx=@i;
 SET @i=@i+1; END;
 SELECT @i=MIN(rownum),@last=MAX(rownum) FROM #Wanted;
 WHILE @i<=@last BEGIN
 INSERT dbo.tSalesOrderDetSched(cSONo,cProdcode,dDelvrySched,ndelvryqty,nOrigSOQty,dOrigDueDate,dDateEntry)
 SELECT @SalesOrder,item,due_date,qty,orig_qty,orig_date,created FROM #Wanted WHERE rownum=@i;
 SET @i=@i+1; END;
 INSERT dbo.tSalesOrderOtherInstruction(cSONo,dSODate,cCustCode,cRefPONo,OtherInstruction,Status,dentry,cuserid,dmodidate,cmodiby)
 SELECT so,so_date,custcode,po,@edi_instruction,'APPROVED',created,'EDI',modified,'EDI' FROM #H WHERE DATALENGTH(@edi_instruction)>0;

 SET @action='INSERT';
 END;
 IF (SELECT COUNT(*) FROM dbo.tSalesOrderDet WHERE cSONo=@SalesOrder)<>(SELECT COUNT(*) FROM #D) OR (SELECT COUNT(*) FROM dbo.tSalesOrderDetSched WHERE cSONo=@SalesOrder)<>(SELECT COUNT(*) FROM #Wanted) OR NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderHed h CROSS JOIN #H x WHERE h.cSONo=@SalesOrder AND ABS(h.ntotalamt-x.grand)<.005) OR EXISTS(SELECT 1 FROM #D d WHERE NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDet x WHERE x.cSONo=@SalesOrder AND x.cProdCode=d.item COLLATE DATABASE_DEFAULT AND x.nqtyord=d.qty AND x.nsrp=d.rate AND x.ntotal=d.amount)) OR EXISTS(SELECT 1 FROM #Wanted w WHERE NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDetSched x WHERE x.cSONo=@SalesOrder AND x.cProdCode=w.item COLLATE DATABASE_DEFAULT AND x.dDelvrySched=w.due_date AND x.ndelvryqty=w.qty)) RAISERROR('Native SO result mismatch.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo=@SalesOrder) UPDATE dbo.tEDITransaction SET SyncedSnapshot=@snap,LastAction=@action,Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName=@integration AND DocumentNo=@SalesOrder;
 ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES(@integration,@SalesOrder,@snap,@action,'Synced',GETDATE(),GETDATE(),0);
 INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@integration,@SalesOrder,@action,'Synced',GETDATE(),'Native trigger-backed SO transfer');
 COMMIT; SELECT @action EDIAction,@SalesOrder SalesOrder; RETURN 10;
 END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END