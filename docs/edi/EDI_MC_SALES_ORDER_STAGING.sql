CREATE PROCEDURE dbo.sp_EDI_SalesOrder
 @SalesOrder varchar(40),
 @LegacyWarehouse varchar(10),
 @LegacyLocation varchar(10),
 @Replace bit=0,
 @UseSnapshot bit=0,
 @WasSkipped bit=NULL OUTPUT,
 @Snapshot nvarchar(max)=NULL OUTPUT
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 IF @SalesOrder IS NULL OR LEN(@SalesOrder)>10 OR LEN(@SalesOrder)=0 OR @SalesOrder LIKE '%[^0-9A-Za-z-]%' OR NULLIF(RTRIM(@LegacyWarehouse),'') IS NULL OR NULLIF(RTRIM(@LegacyLocation),'') IS NULL
 BEGIN RAISERROR('Valid SO number, legacy warehouse and location required.',16,1); RETURN; END;
 CREATE TABLE #H (so varchar(140),company varchar(140),customer varchar(140),custcode varchar(140),so_date datetime,due_date datetime,currency varchar(20),exrate decimal(28,9),total decimal(28,9),grand decimal(28,9),tax decimal(28,9),discount decimal(28,9),status varchar(140),workflow varchar(140),docstatus int,created datetime,modified datetime,po varchar(140),wh varchar(140),manager varchar(140),address varchar(1000),ship varchar(2000),instruction_hex1 varchar(4000),instruction_hex2 varchar(4000),instruction_bytes int,terms_count int,terms_days int,approved_at datetime,cancelled_at datetime);
 CREATE TABLE #D (line_id varchar(140),item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),delivered decimal(28,9),rate decimal(28,12),amount decimal(28,9),due_date datetime,warehouse varchar(140),idx int);
 CREATE TABLE #S (schedule_id varchar(140),line_id varchar(140),item varchar(140),due_date datetime,qty decimal(28,9),orig_qty decimal(28,9),orig_date datetime,created datetime,history varchar(140),confirmation varchar(140),final_qty decimal(28,9));
 DECLARE @remote nvarchar(max), @cmd nvarchar(max);
 SET @remote=N'SELECT s.name,s.company,s.customer,c.custom_legacy_mc_code,s.transaction_date,s.delivery_date,s.currency,s.conversion_rate,s.total,s.grand_total,s.total_taxes_and_charges,s.discount_amount,s.status,s.workflow_state,s.docstatus,s.creation,s.modified,s.po_no,s.set_warehouse,s.custom_account_manager,CAST(LEFT(COALESCE(s.address_display,''''),1000) AS CHAR(1000)),CAST(LEFT(COALESCE(s.shipping_address,''''),2000) AS CHAR(2000)),HEX(SUBSTRING(CAST(CONVERT(COALESCE(s.custom_other_instruction,'''') USING utf16le) AS BINARY),1,2000)),HEX(SUBSTRING(CAST(CONVERT(COALESCE(s.custom_other_instruction,'''') USING utf16le) AS BINARY),2001,2000)),LENGTH(CONVERT(COALESCE(s.custom_other_instruction,'''') USING utf16le)),(SELECT COUNT(*) FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=s.name AND p.parenttype=''Sales Order''),(SELECT MAX(p.credit_days) FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=s.name AND p.parenttype=''Sales Order''),(SELECT MIN(v.creation) FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabVersion'+NCHAR(96)+N' v WHERE v.ref_doctype=''Sales Order'' AND v.docname=s.name AND JSON_CONTAINS(JSON_EXTRACT(CASE WHEN JSON_VALID(v.data)=1 THEN v.data ELSE ''{}'' END,''$.changed''),JSON_ARRAY(''docstatus'',0,1))=1),(SELECT MIN(v.creation) FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabVersion'+NCHAR(96)+N' v WHERE v.ref_doctype=''Sales Order'' AND v.docname=s.name AND JSON_CONTAINS(JSON_EXTRACT(CASE WHEN JSON_VALID(v.data)=1 THEN v.data ELSE ''{}'' END,''$.changed''),JSON_ARRAY(''docstatus'',1,2))=1) FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Order'+NCHAR(96)+N' s LEFT JOIN '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@SalesOrder+'''';
 SET @cmd=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@remote,'''','''''')+N''')';
 INSERT #H EXEC sp_executesql @cmd;
 SET @remote=N'SELECT name,item_code,CAST(LEFT(item_name,500) AS CHAR(500)),uom,qty,delivered_qty,rate,amount,delivery_date,warehouse,idx FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Order Item'+NCHAR(96)+N' WHERE parenttype=''Sales Order'' AND parent='''+@SalesOrder+''' ORDER BY idx';
 SET @cmd=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@remote,'''','''''')+N''')';
 INSERT #D EXEC sp_executesql @cmd;
 SET @remote=N'SELECT name,sales_order_item,item_code,delivery_date,current_total,original_qty,original_delivery_date,creation,history_status,confirmation_status,final_qty FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSO Delivery Schedule'+NCHAR(96)+N' WHERE sales_order='''+@SalesOrder+''' AND docstatus<>2';
 SET @cmd=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@remote,'''','''''')+N''')';
 INSERT #S EXEC sp_executesql @cmd;
 SET @WasSkipped=0;
 DECLARE @sourceSnapshot nvarchar(max),@stageSnapshot nvarchar(max),@combined nvarchar(max);
 IF @UseSnapshot=1
 BEGIN
 SET @sourceSnapshot=CONVERT(nvarchar(max),(SELECT 4 AS mapping_version,@LegacyWarehouse AS warehouse,@LegacyLocation AS location,
 (SELECT * FROM #H ORDER BY so FOR XML RAW('h'),TYPE),
 (SELECT * FROM #D ORDER BY line_id FOR XML RAW('d'),TYPE),
 (SELECT * FROM #S ORDER BY schedule_id FOR XML RAW('s'),TYPE),
 (SELECT m.cCustCode,m.cSMcode FROM dbo.MCustomer m JOIN #H h ON m.cCustCode=h.custcode COLLATE DATABASE_DEFAULT ORDER BY m.cCustCode,m.cSMcode FOR XML RAW('customer'),TYPE),
 (SELECT f.cprodcode FROM dbo.tFGMastFile f JOIN #D d ON f.cprodcode=d.item COLLATE DATABASE_DEFAULT ORDER BY f.cprodcode FOR XML RAW('product'),TYPE),
 (SELECT m.cSMcode FROM dbo.MSalesMan m WHERE EXISTS(SELECT 1 FROM dbo.MCustomer c JOIN #H h ON c.cCustCode=h.custcode COLLATE DATABASE_DEFAULT WHERE c.cSMcode=m.cSMcode) ORDER BY m.cSMcode FOR XML RAW('salesman'),TYPE)
 FOR XML RAW('source'),TYPE));
 SET @stageSnapshot=CONVERT(nvarchar(max),(SELECT
 (SELECT * FROM dbo.tSalesOrderHed_EDI WHERE cSONo=@SalesOrder FOR XML RAW('h'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderDet_EDI WHERE cSONo=@SalesOrder ORDER BY cprodcode FOR XML RAW('d'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderDetSched_EDI WHERE cSONo=@SalesOrder ORDER BY OrderKey FOR XML RAW('s'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderOtherInstruction_EDI WHERE cSONo=@SalesOrder FOR XML RAW('i'),TYPE,BINARY BASE64)
 FOR XML RAW('stage'),TYPE));
 SET @combined=CONVERT(nvarchar(max),(SELECT @sourceSnapshot AS source_data,@stageSnapshot AS staging_data FOR XML RAW('snapshot'),TYPE));
 IF @Replace=1 AND EXISTS(SELECT 1 FROM #H WHERE company='Multiplast Corporation' AND docstatus IN (1,2)) AND NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderHed WHERE cSONo=@SalesOrder)
 AND EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI WHERE cSONo=@SalesOrder)
 AND EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesOrder_MC_WSL' AND DocumentNo=@SalesOrder AND Status='Synced' AND CONVERT(varbinary(max),SyncedSnapshot)=CONVERT(varbinary(max),@combined))
 BEGIN SET @WasSkipped=1; SET @Snapshot=@combined; RETURN; END;
 END;
 IF (SELECT COUNT(*) FROM #H)=1 AND EXISTS(SELECT 1 FROM #H WHERE docstatus=2 AND company='Multiplast Corporation')
 BEGIN
 BEGIN TRY
 BEGIN TRANSACTION;
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderHed WHERE cSONo=@SalesOrder) RAISERROR('SO number collides with original ARISMC transaction.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cSONo=@SalesOrder) RAISERROR('Cancellation staging header missing; no new order inserted.',16,1);
 IF @Replace=0 RAISERROR('Explicit Replace=1 required for cancellation.',16,1);
 IF EXISTS(SELECT 1 FROM #H WHERE instruction_bytes IS NULL OR instruction_bytes>4000 OR instruction_bytes<0 OR instruction_bytes%2<>0 OR ISNULL(DATALENGTH(instruction_hex1),0)+ISNULL(DATALENGTH(instruction_hex2),0)<>instruction_bytes*2) RAISERROR('Other Instruction encoding invalid.',16,1);
 DECLARE @cancel_instruction nvarchar(2000);
 SELECT @cancel_instruction=CONVERT(nvarchar(2000),CONVERT(varbinary(4000),ISNULL(instruction_hex1,'')+ISNULL(instruction_hex2,''),2)) FROM #H;
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI e LEFT JOIN dbo.tSalesOrderOtherInstruction_EDI i ON i.cSONo=e.cSONo WHERE e.cSONo=@SalesOrder AND (DATALENGTH(ISNULL(i.OtherInstruction,N''))<>DATALENGTH(ISNULL(@cancel_instruction,N'')) OR CONVERT(varbinary(4000),ISNULL(i.OtherInstruction,N''))<>CONVERT(varbinary(4000),ISNULL(@cancel_instruction,N'')))) RAISERROR('Approved Other Instruction differs from source; synchronization rejected.',16,1);
 IF EXISTS(SELECT 1 FROM #H WHERE so=@SalesOrder AND (cancelled_at IS NULL OR approved_at IS NULL OR cancelled_at<approved_at)) RAISERROR('Recorded cancellation event missing or invalid; review required.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderDet_EDI WHERE cSONo=@SalesOrder AND (ISNULL(nqtydel,0)<>0 OR ISNULL(nWTqty,0)<>0)) RAISERROR('Cancellation blocked: existing delivered or transferred quantities require reconciliation.',16,1);
 UPDATE e SET cstatus='CANCELLED',dmodidate=h.cancelled_at,cmodiby='EDI',dCancelDate=h.cancelled_at FROM dbo.tSalesOrderHed_EDI e JOIN #H h ON e.cSONo=h.so WHERE e.cSONo=@SalesOrder AND (e.cstatus<>'CANCELLED' OR e.dCancelDate IS NULL OR e.dCancelDate<>h.cancelled_at);
 UPDATE i SET Status='CANCELLED',dmodidate=h.cancelled_at,cmodiby='EDI' FROM dbo.tSalesOrderOtherInstruction_EDI i JOIN #H h ON i.cSONo=h.so WHERE i.cSONo=@SalesOrder AND i.Status<>'CANCELLED';

 IF @UseSnapshot=1 BEGIN SET @stageSnapshot=CONVERT(nvarchar(max),(SELECT
 (SELECT * FROM dbo.tSalesOrderHed_EDI WHERE cSONo=@SalesOrder FOR XML RAW('h'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderDet_EDI WHERE cSONo=@SalesOrder ORDER BY cprodcode FOR XML RAW('d'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderDetSched_EDI WHERE cSONo=@SalesOrder ORDER BY OrderKey FOR XML RAW('s'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderOtherInstruction_EDI WHERE cSONo=@SalesOrder FOR XML RAW('i'),TYPE,BINARY BASE64)
 FOR XML RAW('stage'),TYPE)); SET @Snapshot=CONVERT(nvarchar(max),(SELECT @sourceSnapshot AS source_data,@stageSnapshot AS staging_data FOR XML RAW('snapshot'),TYPE)); END;
 COMMIT TRANSACTION;
 SELECT @SalesOrder AS sales_order,'CANCELLED' AS status;
 RETURN;
 END TRY
 BEGIN CATCH
 IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
 DECLARE @cancel_error nvarchar(2048); SET @cancel_error=ERROR_MESSAGE(); RAISERROR('%s',16,1,@cancel_error); RETURN;
 END CATCH;
 END;
 IF (SELECT COUNT(*) FROM #H)<>1 OR NOT EXISTS(SELECT 1 FROM #D)
 BEGIN RAISERROR('Source header or items missing.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #H WHERE company<>'Multiplast Corporation' OR docstatus<>1 OR status NOT IN ('To Deliver and Bill','Completed','To Bill') OR currency<>'PHP' OR ISNULL(tax,0)<>0 OR ISNULL(discount,0)<>0 OR ABS(grand-total)>0.005 OR terms_count<>1 OR terms_days IS NULL OR LEN(ISNULL(custcode,'')) NOT BETWEEN 1 AND 5 OR LEN(ISNULL(po,''))>20)
 BEGIN RAISERROR('Pilot supports submitted eligible MC PHP orders with one payment term, no separate tax/discount and valid legacy codes.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D WHERE LEN(ISNULL(item,'')) NOT BETWEEN 1 AND 10 OR LEN(ISNULL(uom,'')) NOT BETWEEN 1 AND 6 OR due_date IS NULL OR qty<=0  OR ABS(qty-ROUND(qty,0))>0.00000001 OR ABS(amount-ROUND(amount,2))>0.00000001 OR ABS(qty*rate-amount)>0.01)
 OR EXISTS(SELECT item COLLATE SQL_Latin1_General_CP1_CI_AS FROM #D GROUP BY item COLLATE SQL_Latin1_General_CP1_CI_AS HAVING COUNT(*)>1)
 BEGIN RAISERROR('Unsupported duplicate item, quantity, price, delivery or code in pilot.',16,1); RETURN; END;
 IF @LegacyWarehouse<>'MULTI' OR @LegacyLocation<>'H' OR EXISTS(SELECT 1 FROM #D WHERE ISNULL(warehouse,'')<>'FG - MC1' OR ISNULL(delivered,0)<0 OR ISNULL(delivered,0)>qty) OR EXISTS(SELECT 1 FROM #H WHERE ISNULL(wh,'') NOT IN ('','FG - MC1'))
 BEGIN RAISERROR('MC pilot requires FG - MC1, MULTI/H and valid delivered quantity.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D WHERE NOT EXISTS(SELECT 1 FROM dbo.tFGMastFile f WHERE f.cprodcode=#D.item COLLATE SQL_Latin1_General_CP1_CI_AS))
 BEGIN RAISERROR('MC legacy product mapping missing.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #H WHERE ABS(grand-(SELECT SUM(amount) FROM #D))>0.005)
 BEGIN RAISERROR('Header and detail totals do not reconcile.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #S WHERE history IS NULL OR history<>'Verified' OR due_date IS NULL OR qty<0 OR orig_qty<0 OR ABS(qty-ROUND(qty,0))>0.00000001 OR ABS(orig_qty-ROUND(orig_qty,0))>0.00000001 OR NOT EXISTS(SELECT 1 FROM #D d WHERE d.line_id=#S.line_id AND d.item=#S.item))
 BEGIN RAISERROR('Schedule history, linkage or quantities unsupported.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #D d WHERE EXISTS(SELECT 1 FROM #S s WHERE s.line_id=d.line_id) AND ABS(d.qty-(SELECT SUM(s.qty) FROM #S s WHERE s.line_id=d.line_id))>0.005)
 BEGIN RAISERROR('Schedule quantities differ from SO item quantities.',16,1); RETURN; END;
 DECLARE @sm char(2),@matches int;
 SELECT @sm=MAX(m.cSMcode),@matches=COUNT(*) FROM dbo.MCustomer m JOIN #H h ON m.cCustCode=h.custcode COLLATE SQL_Latin1_General_CP1_CI_AS;
 IF @matches<>1 OR NULLIF(RTRIM(@sm),'') IS NULL OR NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMcode=@sm)
 BEGIN RAISERROR('Legacy customer or salesperson mapping missing or ambiguous.',16,1); RETURN; END;
 IF EXISTS(SELECT 1 FROM #H WHERE (instruction_bytes IS NULL OR instruction_bytes>4000 OR instruction_bytes<0 OR instruction_bytes%2<>0 OR ISNULL(DATALENGTH(instruction_hex1),0)+ISNULL(DATALENGTH(instruction_hex2),0)<>instruction_bytes*2)) BEGIN RAISERROR('Other Instruction exceeds nvarchar(2000) capacity or source encoding is incomplete.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #H WHERE approved_at IS NULL) BEGIN RAISERROR('Recorded Sales Order submission event missing; review required.',16,1); RETURN; END;
BEGIN TRY
 BEGIN TRANSACTION;
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderHed WHERE cSONo=@SalesOrder)
 BEGIN RAISERROR('SO number collides with original ARISMC transaction.',16,1); END;
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI WITH (UPDLOCK,HOLDLOCK) WHERE cSONo=@SalesOrder) AND @Replace=0
 BEGIN RAISERROR('Staging order exists. Explicit Replace=1 required for refresh.',16,1); END;


 DECLARE @edi_instruction nvarchar(2000),@edi_existing bit;
 SET @edi_existing=0;
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cSONo=@SalesOrder) SET @edi_existing=1;
 SELECT @edi_instruction=CONVERT(nvarchar(2000),CONVERT(varbinary(4000),ISNULL(instruction_hex1,'')+ISNULL(instruction_hex2,''),2)) FROM #H WHERE so=@SalesOrder;
 IF @edi_existing=1 AND EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI e LEFT JOIN dbo.tSalesOrderOtherInstruction_EDI i ON i.cSONo=e.cSONo WHERE e.cSONo=@SalesOrder AND (DATALENGTH(ISNULL(i.OtherInstruction,N''))<>DATALENGTH(ISNULL(@edi_instruction,N'')) OR CONVERT(varbinary(4000),ISNULL(i.OtherInstruction,N''))<>CONVERT(varbinary(4000),ISNULL(@edi_instruction,N''))))
 RAISERROR('Approved Other Instruction differs from source; synchronization rejected.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI WHERE cSONo=@SalesOrder AND cstatus='CANCELLED') RAISERROR('Cancelled staging SO cannot be reactivated.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderHed_EDI WHERE cSONo=@SalesOrder)
 BEGIN
  INSERT dbo.tSalesOrderHed_EDI(cSONo,dSODate,cCustCode,cAddress,cDelto,nTerms,ddeldate,cSMcode,cRefPONo,cCurrency,nrate,ntotalamt,cstatus,dentry,cuserid,dmodidate,cmodiby,Location,DefaultWhouse,dOrigDueDate,dapproved)
 SELECT so,so_date,custcode,LEFT(REPLACE(REPLACE(address,'<br>',' '),'<br/>',' '),100),LEFT(REPLACE(REPLACE(ship,'<br>',' '),'<br/>',' '),500),terms_days,due_date,@sm,po,'P',exrate,grand,'APPROVED',created,'EDI',modified,'EDI',@LegacyLocation,@LegacyWarehouse,due_date,approved_at FROM #H;

 END
 ELSE
 BEGIN
 UPDATE e SET dSODate=h.so_date,cCustCode=h.custcode,cAddress=LEFT(REPLACE(REPLACE(h.address,'<br>',' '),'<br/>',' '),100),cDelto=LEFT(REPLACE(REPLACE(h.ship,'<br>',' '),'<br/>',' '),500),nTerms=h.terms_days,ddeldate=h.due_date,cSMcode=@sm,cRefPONo=h.po,cCurrency='P',nrate=h.exrate,ntotalamt=h.grand,cstatus='APPROVED',dapproved=h.approved_at,dmodidate=h.modified,cmodiby='EDI',Location=@LegacyLocation,DefaultWhouse=@LegacyWarehouse
 FROM dbo.tSalesOrderHed_EDI e CROSS JOIN #H h WHERE e.cSONo=@SalesOrder AND EXISTS(
 SELECT e.dSODate,e.cCustCode,e.cAddress,e.cDelto,e.nTerms,e.ddeldate,e.cSMcode,e.cRefPONo,e.cCurrency,e.nrate,e.ntotalamt,e.cstatus,e.dapproved,e.Location,e.DefaultWhouse
 EXCEPT SELECT h.so_date,h.custcode,LEFT(REPLACE(REPLACE(h.address,'<br>',' '),'<br/>',' '),100),LEFT(REPLACE(REPLACE(h.ship,'<br>',' '),'<br/>',' '),500),h.terms_days,h.due_date,@sm,h.po,'P',CONVERT(numeric(18,5),h.exrate),CONVERT(numeric(22,2),h.grand),'APPROVED',h.approved_at,@LegacyLocation,@LegacyWarehouse);
 END;
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderDet_EDI e WHERE e.cSONo=@SalesOrder AND NOT EXISTS(SELECT 1 FROM #D d WHERE d.item COLLATE DATABASE_DEFAULT=e.cprodcode))
 RAISERROR('Removed item requires review; existing detail identities preserved.',16,1);
 UPDATE e SET cproddesc=LEFT(d.descr,60),cunit=d.uom,nqtyord=d.qty,nsrp=d.rate,ntotal=d.amount
 FROM dbo.tSalesOrderDet_EDI e JOIN #D d ON e.cprodcode=d.item COLLATE DATABASE_DEFAULT WHERE e.cSONo=@SalesOrder AND EXISTS(SELECT e.cproddesc,e.cunit,e.nqtyord,e.nsrp,e.ntotal EXCEPT SELECT LEFT(d.descr,60),d.uom,d.qty,d.rate,d.amount);
  INSERT dbo.tSalesOrderDet_EDI(cSONo,cprodcode,cproddesc,cunit,nqtyord,nqtydel,nsrp,ntotal,nOrigSOQty,dOrigDueDate)
 SELECT @SalesOrder,item,LEFT(descr,60),uom,qty,0,rate,amount,qty,due_date FROM #D d WHERE NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDet_EDI e WHERE e.cSONo=@SalesOrder AND e.cprodcode=d.item COLLATE DATABASE_DEFAULT) ORDER BY idx;

 SELECT CAST(schedule_id AS varchar(140)) AS sid,item COLLATE DATABASE_DEFAULT AS item,due_date,qty,orig_qty,orig_date,created,CAST(NULL AS numeric(18,0)) AS matched_key INTO #DesiredSchedules FROM #S WHERE qty>0
 UNION ALL SELECT CAST('fallback:'+d.line_id AS varchar(140)),d.item,d.due_date,d.qty,0,NULL,h.created,NULL FROM #D d CROSS JOIN #H h WHERE NOT EXISTS(SELECT 1 FROM #S x WHERE x.line_id=d.line_id);
 IF EXISTS(SELECT item,due_date,qty,orig_qty,orig_date,created FROM #DesiredSchedules GROUP BY item,due_date,qty,orig_qty,orig_date,created HAVING COUNT(*)>1)
 RAISERROR('Ambiguous duplicate schedule; stable mapping required.',16,1);
 UPDATE d SET matched_key=e.OrderKey FROM #DesiredSchedules d JOIN dbo.tSalesOrderDetSched_EDI e ON e.cSONo=@SalesOrder AND e.cProdcode=d.item AND e.dDelvrySched=d.due_date AND e.ndelvryqty=d.qty
 WHERE (SELECT COUNT(*) FROM dbo.tSalesOrderDetSched_EDI x WHERE x.cSONo=@SalesOrder AND x.cProdcode=d.item AND x.dDelvrySched=d.due_date AND x.ndelvryqty=d.qty)=1
 AND (SELECT COUNT(*) FROM #DesiredSchedules x WHERE x.item=d.item AND x.due_date=d.due_date AND x.qty=d.qty)=1;
 -- Match a unique surviving original schedule before the one-to-one fallback.
 UPDATE d SET matched_key=e.OrderKey FROM #DesiredSchedules d JOIN dbo.tSalesOrderDetSched_EDI e ON e.cSONo=@SalesOrder AND e.cProdcode=d.item AND e.dDelvrySched=d.due_date
 WHERE d.matched_key IS NULL AND d.orig_qty>0 AND d.orig_date=d.due_date
 AND NOT EXISTS(SELECT 1 FROM #DesiredSchedules x WHERE x.matched_key=e.OrderKey)
 AND (SELECT COUNT(*) FROM #DesiredSchedules x WHERE x.item=d.item AND x.due_date=d.due_date AND x.matched_key IS NULL)=1
 AND (SELECT COUNT(*) FROM dbo.tSalesOrderDetSched_EDI x WHERE x.cSONo=@SalesOrder AND x.cProdcode=d.item AND x.dDelvrySched=d.due_date AND NOT EXISTS(SELECT 1 FROM #DesiredSchedules y WHERE y.matched_key=x.OrderKey))=1;
 UPDATE d SET matched_key=e.OrderKey FROM #DesiredSchedules d JOIN dbo.tSalesOrderDetSched_EDI e ON e.cSONo=@SalesOrder AND e.cProdcode=d.item
 WHERE d.matched_key IS NULL AND NOT EXISTS(SELECT 1 FROM #DesiredSchedules x WHERE x.matched_key=e.OrderKey)
 AND (SELECT COUNT(*) FROM #DesiredSchedules x WHERE x.item=d.item AND x.matched_key IS NULL)=1
 AND (SELECT COUNT(*) FROM dbo.tSalesOrderDetSched_EDI x WHERE x.cSONo=@SalesOrder AND x.cProdcode=d.item AND NOT EXISTS(SELECT 1 FROM #DesiredSchedules y WHERE y.matched_key=x.OrderKey))=1;
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderDetSched_EDI e WHERE e.cSONo=@SalesOrder AND NOT EXISTS(SELECT 1 FROM #DesiredSchedules d WHERE d.matched_key=e.OrderKey))
 RAISERROR('Removed or ambiguous schedule requires review; existing schedule identities preserved.',16,1);
 -- Backfill a verified original commitment only for an unambiguous one-to-one schedule.
 UPDATE e SET nOrigSOQty=b.orig_qty,dOrigDueDate=b.orig_date
 FROM dbo.tSalesOrderDetSched_EDI e
 JOIN #DesiredSchedules d ON d.matched_key=e.OrderKey
 JOIN #S b ON b.item COLLATE DATABASE_DEFAULT=d.item AND b.orig_qty>0 AND b.orig_date IS NOT NULL AND b.history='Verified'
 WHERE e.cSONo=@SalesOrder AND ISNULL(e.nOrigSOQty,0)=0 AND e.dOrigDueDate IS NULL
 AND (SELECT COUNT(*) FROM #S x WHERE x.item COLLATE DATABASE_DEFAULT=d.item AND x.orig_qty>0)=1
 AND (SELECT COUNT(*) FROM #DesiredSchedules x WHERE x.item=d.item)=1
 AND (SELECT COUNT(*) FROM dbo.tSalesOrderDetSched_EDI x WHERE x.cSONo=@SalesOrder AND x.cProdcode=d.item)=1
 AND b.orig_qty=(SELECT nOrigSOQty FROM dbo.tSalesOrderDet_EDI x WHERE x.cSONo=@SalesOrder AND x.cprodcode=d.item)
 AND b.orig_date=(SELECT dOrigDueDate FROM dbo.tSalesOrderDet_EDI x WHERE x.cSONo=@SalesOrder AND x.cprodcode=d.item);
 -- Recover original commitment on a uniquely matched surviving original schedule after a split.
 UPDATE e SET nOrigSOQty=d.orig_qty,dOrigDueDate=d.orig_date
 FROM dbo.tSalesOrderDetSched_EDI e JOIN #DesiredSchedules d ON d.matched_key=e.OrderKey
 WHERE e.cSONo=@SalesOrder AND ISNULL(e.nOrigSOQty,0)=0 AND e.dOrigDueDate IS NULL
 AND d.orig_qty>0 AND d.orig_date=d.due_date AND e.dDelvrySched=d.orig_date
 AND (SELECT COUNT(*) FROM #DesiredSchedules x WHERE x.item=d.item AND x.orig_qty>0)=1
 AND NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDetSched_EDI x WHERE x.cSONo=@SalesOrder AND x.cProdcode=d.item AND ISNULL(x.nOrigSOQty,0)>0)
 AND EXISTS(SELECT 1 FROM dbo.tSalesOrderDet_EDI x WHERE x.cSONo=@SalesOrder AND x.cprodcode=d.item AND x.nOrigSOQty=d.orig_qty AND x.dOrigDueDate=d.orig_date);
 UPDATE e SET dDelvrySched=d.due_date,ndelvryqty=d.qty FROM dbo.tSalesOrderDetSched_EDI e JOIN #DesiredSchedules d ON d.matched_key=e.OrderKey WHERE e.cSONo=@SalesOrder AND (e.dDelvrySched<>d.due_date OR e.ndelvryqty<>d.qty);
 INSERT dbo.tSalesOrderDetSched_EDI(cSONo,cProdcode,dDelvrySched,ndelvryqty,nOrigSOQty,dOrigDueDate,dDateEntry)
 SELECT @SalesOrder,item,due_date,qty,orig_qty,orig_date,created FROM #DesiredSchedules WHERE matched_key IS NULL;

 INSERT dbo.tSalesOrderOtherInstruction_EDI(cSONo,dSODate,cCustCode,cRefPONo,OtherInstruction,Status,dentry,cuserid,dmodidate,cmodiby)
 SELECT h.so,h.so_date,h.custcode,h.po,@edi_instruction,'APPROVED',h.created,'EDI',h.modified,'EDI'
 FROM #H h WHERE h.so=@SalesOrder AND @edi_existing=0 AND DATALENGTH(@edi_instruction)>0 AND NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderOtherInstruction_EDI i WHERE i.cSONo=h.so);
 -- Clear obsolete instruction copy on EDI staging headers only.
 UPDATE dbo.tSalesOrderHed_EDI SET OtherInstruction=NULL WHERE cSONo=@SalesOrder AND OtherInstruction IS NOT NULL;
 -- Preserve transfer quantities; only reconcile deliveries after staging coverage matches ERPNext.
 IF EXISTS(SELECT 1 FROM #D d WHERE ABS(ISNULL(d.delivered,0)-ISNULL((SELECT SUM(x.nqty) FROM dbo.tDRHed_EDI h JOIN dbo.tDRDet_EDI x ON x.cDRNo=h.cDRNo WHERE h.cSONo=@SalesOrder AND x.cProdCode=d.item COLLATE DATABASE_DEFAULT AND h.cstatus IN ('SUBMITTED','ACTIVE')),0))>0.005) RAISERROR('Delivery staging coverage differs from ERPNext; synchronize DN first.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tSalesOrderDet_EDI WHERE cSONo=@SalesOrder AND (ISNULL(nWTqty,0)>nqtyord OR ISNULL(nWTqty,0)<0)) RAISERROR('Existing transfer quantity exceeds revised order or is negative.',16,1);
 EXEC dbo.sp_EDI_ReconcileSODelivery @SalesOrder=@SalesOrder;
 IF @UseSnapshot=1 BEGIN SET @stageSnapshot=CONVERT(nvarchar(max),(SELECT
 (SELECT * FROM dbo.tSalesOrderHed_EDI WHERE cSONo=@SalesOrder FOR XML RAW('h'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderDet_EDI WHERE cSONo=@SalesOrder ORDER BY cprodcode FOR XML RAW('d'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderDetSched_EDI WHERE cSONo=@SalesOrder ORDER BY OrderKey FOR XML RAW('s'),TYPE,BINARY BASE64),
 (SELECT * FROM dbo.tSalesOrderOtherInstruction_EDI WHERE cSONo=@SalesOrder FOR XML RAW('i'),TYPE,BINARY BASE64)
 FOR XML RAW('stage'),TYPE)); SET @Snapshot=CONVERT(nvarchar(max),(SELECT @sourceSnapshot AS source_data,@stageSnapshot AS staging_data FOR XML RAW('snapshot'),TYPE)); END;
 COMMIT TRANSACTION;
 SELECT @SalesOrder AS sales_order,(SELECT COUNT(*) FROM #D) AS detail_rows,(SELECT COUNT(*) FROM #S WHERE qty>0) AS explicit_schedule_rows,(SELECT COUNT(*) FROM #D d WHERE NOT EXISTS(SELECT 1 FROM #S s WHERE s.line_id=d.line_id)) AS fallback_schedule_rows,(SELECT grand FROM #H) AS source_total,@sm AS legacy_salesperson;
 END TRY
 BEGIN CATCH
 IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
 DECLARE @msg nvarchar(2048); SET @msg=ERROR_MESSAGE(); RAISERROR('%s',16,1,@msg);
 END CATCH;
END
