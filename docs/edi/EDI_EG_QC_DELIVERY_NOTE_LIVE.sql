CREATE PROCEDURE dbo.sp_EDI_EG_DeliveryNote_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @DRNo varchar(140), @Post bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON; SET ARITHABORT ON;
IF NULLIF(LTRIM(RTRIM(@DRNo)),'') IS NULL OR @DRNo LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid DR number or Delivery Note name',16,1); RETURN; END;
DECLARE @DeliveryNote varchar(140), @resolve nvarchar(max), @resolve_cmd nvarchar(max);
CREATE TABLE #ids (name varchar(140));
SET @resolve=N'SELECT name FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabDelivery Note'+NCHAR(96)+N' WHERE company=''QC Styropackaging Corporation'' AND docstatus=1 AND is_return=0 AND (name='''+@DRNo+''' OR custom_dr_number='''+@DRNo+''')';
SET @resolve_cmd=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@resolve,'''','''''')+N''')';
INSERT #ids EXEC sp_executesql @resolve_cmd;
IF (SELECT COUNT(*) FROM #ids)<>1 BEGIN RAISERROR('No unique submitted QC Delivery Note for specified DR or DN.',16,1); RETURN; END;
SELECT @DeliveryNote=name FROM #ids;
CREATE TABLE #h (dr varchar(140),dt datetime,cust varchar(140),company varchar(140),ds int,ret int,wh varchar(140),po varchar(140),addr varchar(1000),ship varchar(1000),nm varchar(200),created datetime,modified datetime,total decimal(28,9));
CREATE TABLE #d (item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),orig decimal(28,9),rate decimal(28,12),amount decimal(28,9),conv decimal(28,9),cost decimal(28,9),so varchar(140),lot varchar(140),wh varchar(140),terms int,line_id varchar(140),schedule_id varchar(140),schedule_match int,source_so_line varchar(140),edi_stock_uom varchar(140),edi_stock_qty decimal(28,9),edi_so_factor decimal(28,9),edi_so_stock_uom varchar(140),edi_so_stock_qty decimal(28,9));
DECLARE @r nvarchar(max),@q nvarchar(max),@dr varchar(10),@sm char(2),@so varchar(10),@wh char(5),@terms int;
SET @r=N'SELECT d.custom_dr_number,d.posting_date,c.custom_legacy_qc_code,d.company,d.docstatus,d.is_return,d.set_warehouse,d.po_no,CAST(LEFT(d.address_display,1000) AS CHAR(1000)),CAST(LEFT(d.shipping_address,1000) AS CHAR(1000)),d.customer_name,d.creation,d.modified,d.grand_total FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabDelivery Note'+NCHAR(96)+N' d LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabCustomer'+NCHAR(96)+N' c ON c.name=d.customer WHERE d.name='''+@DeliveryNote+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')'; INSERT #h EXEC sp_executesql @q;
SET @r=N'SELECT i.item_code,CAST(LEFT(i.item_name,500) AS CHAR(500)),i.uom,i.qty,s.qty,i.rate,i.amount,i.conversion_factor,i.incoming_rate,i.against_sales_order,COALESCE(NULLIF(i.custom_lot_number,''''),i.batch_no),i.warehouse,(SELECT MAX(p.credit_days) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=i.against_sales_order AND p.parenttype=''Sales Order''),i.name,i.custom_so_delivery_schedule,(SELECT COUNT(*) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSO Delivery Schedule'+NCHAR(96)+N' z WHERE z.name=i.custom_so_delivery_schedule AND z.sales_order=i.against_sales_order AND z.sales_order_item=i.so_detail AND z.item_code=i.item_code AND z.docstatus<>2),i.so_detail,i.stock_uom,i.stock_qty,s.conversion_factor,s.stock_uom,s.stock_qty FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabDelivery Note Item'+NCHAR(96)+N' i LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Order Item'+NCHAR(96)+N' s ON s.name=i.so_detail AND s.parent=i.against_sales_order WHERE i.parent='''+@DeliveryNote+''' ORDER BY i.idx';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')'; INSERT #d EXEC sp_executesql @q;
-- EDI stock-unit normalization before legacy validation and consolidation.
IF EXISTS(SELECT 1 FROM #d d WHERE d.conv IS NULL OR d.conv<=0 OR d.edi_stock_qty IS NULL OR d.qty IS NULL OR NULLIF(LTRIM(RTRIM(d.edi_stock_uom)),'') IS NULL OR NULLIF(LTRIM(RTRIM(d.uom)),'') IS NULL OR d.rate IS NULL OR d.amount IS NULL OR d.qty<=0 OR d.edi_stock_qty<=0 OR ABS(d.qty*d.conv-d.edi_stock_qty)>0.000001 OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' AND NULLIF(RTRIM(m.cunit),'') IS NOT NULL)=0 OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE')<>1) BEGIN RAISERROR('Invalid stock conversion or legacy item unit mapping.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d WHERE edi_so_factor IS NULL OR edi_so_factor<=0 OR orig IS NULL OR edi_so_stock_qty IS NULL OR edi_so_stock_uom IS NULL OR edi_so_stock_uom<>edi_stock_uom OR ABS(orig*edi_so_factor-edi_so_stock_qty)>0.000001) BEGIN RAISERROR('Invalid original SO stock quantity.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d d JOIN dbo.tfgmastfile m ON m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' WHERE UPPER(RTRIM(d.edi_stock_uom)) COLLATE DATABASE_DEFAULT<>UPPER(RTRIM(m.cunit)) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('PC','PCS') AND UPPER(RTRIM(m.cunit)) IN ('PC','PCS')) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('PCK','PKS') AND UPPER(RTRIM(m.cunit)) IN ('PCK','PKS')) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('KG','KGS') AND UPPER(RTRIM(m.cunit)) IN ('KG','KGS'))) BEGIN RAISERROR('ERP Stock UOM and legacy master unit differ; review required.',16,1); RETURN; END;
UPDATE d SET uom=RTRIM(m.cunit),qty=d.edi_stock_qty,rate=d.rate/NULLIF(d.conv,0),orig=d.edi_so_stock_qty,conv=1 FROM #d d JOIN dbo.tfgmastfile m ON m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE';
ALTER TABLE #d DROP COLUMN edi_stock_uom,edi_stock_qty,edi_so_factor,edi_so_stock_uom,edi_so_stock_qty;

IF (SELECT COUNT(*) FROM #h)<>1 OR NOT EXISTS(SELECT 1 FROM #d) OR EXISTS(SELECT 1 FROM #h WHERE ds<>1 OR ret<>0 OR company<>'QC Styropackaging Corporation' OR ISNULL(LEN(dr),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR LEN(ISNULL(po,''))>20) BEGIN RAISERROR('Unsupported DN header',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d WHERE ISNULL(LEN(item),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(uom),0) NOT BETWEEN 1 AND 6 OR LEN(descr)>60 OR qty<=0 OR orig IS NULL OR ISNULL(LEN(so),0) NOT BETWEEN 1 AND 10 OR conv<>1 OR LEN(ISNULL(lot,''))>10 OR terms IS NULL OR ABS(qty*rate-amount)>.01) OR (SELECT COUNT(DISTINCT so) FROM #d)<>1 OR (SELECT COUNT(DISTINCT terms) FROM #d)<>1 BEGIN RAISERROR('Unsupported DN detail',16,1); RETURN; END;
SELECT @dr=dr FROM #h; SELECT @so=MAX(so),@terms=MAX(terms) FROM #d;

DECLARE @routeSourceFG varchar(140),@routeCustomer varchar(5); SELECT @routeSourceFG=wh,@routeCustomer=cust FROM #h;
EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@routeSourceFG,@LegacyWarehouse=@wh OUTPUT,@LegacyCustomer=@routeCustomer;
SELECT @sm=MAX(m.cSMcode) FROM dbo.MCustomer m JOIN #h h ON m.cCustCode=h.cust COLLATE DATABASE_DEFAULT;
IF @wh IS NULL OR @sm IS NULL OR EXISTS(SELECT 1 FROM #d d CROSS JOIN #h h WHERE ISNULL(d.wh,'')<>h.wh) OR EXISTS(SELECT 1 FROM #h WHERE ABS(total-(SELECT SUM(amount) FROM #d))>.01) BEGIN RAISERROR('Mapping or totals invalid.',16,1); RETURN; END;
IF (SELECT COUNT(*) FROM dbo.MCustomer m JOIN #h h ON m.cCustCode=h.cust COLLATE DATABASE_DEFAULT)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMcode=@sm) OR NOT EXISTS(SELECT 1 FROM dbo.SystemData WHERE cWhouse=@wh) BEGIN RAISERROR('Legacy master mapping missing or ambiguous.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d WHERE qty<>ROUND(qty,2) OR orig<>ROUND(orig,2) OR NOT EXISTS(SELECT 1 FROM dbo.tFGMastFile m WHERE m.cProdCode=#d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE')) BEGIN RAISERROR('Unsupported quantity precision or inactive legacy item.',16,1); RETURN; END;

IF @Post IS NULL OR @@TRANCOUNT<>0 OR EXISTS(SELECT 1 FROM #d WHERE schedule_match<>1 OR ISNULL(schedule_id,'')='' OR ISNULL(line_id,'')='' OR amount<>ROUND(amount,2)) BEGIN RAISERROR('Unsupported or ambiguous DR item/schedule identity.',16,1); RETURN; END;

-- Consolidate the native item/location/lot key, retaining individual ERP source rows.
IF EXISTS(SELECT 1 FROM #d GROUP BY line_id HAVING COUNT(*)<>1) OR EXISTS(SELECT 1 FROM #d WHERE ISNULL(source_so_line,'')='') OR EXISTS(SELECT 1 FROM #d GROUP BY item COLLATE DATABASE_DEFAULT,ISNULL(NULLIF(lot,''),'-') COLLATE DATABASE_DEFAULT HAVING MIN(uom)<>MAX(uom) OR MIN(rate)<>MAX(rate) OR MIN(conv)<>MAX(conv)) BEGIN RAISERROR('Ambiguous source line or mixed unit/price in DR group.',16,1); RETURN; END;
SELECT * INTO #RawDRItems FROM #d;
UPDATE #RawDRItems SET lot=ISNULL(NULLIF(lot,''),'-');
DELETE FROM #d;
SELECT item COLLATE DATABASE_DEFAULT item,lot COLLATE DATABASE_DEFAULT lot,source_so_line,MAX(orig) orig INTO #DRSourceQty FROM #RawDRItems GROUP BY item COLLATE DATABASE_DEFAULT,lot COLLATE DATABASE_DEFAULT,source_so_line;
SELECT item,lot,SUM(orig) orig INTO #DRGroupOrig FROM #DRSourceQty GROUP BY item,lot;
INSERT #d(item,descr,uom,qty,orig,rate,amount,conv,cost,so,lot,wh,terms,line_id,schedule_id,schedule_match,source_so_line)
SELECT r.item COLLATE DATABASE_DEFAULT,MIN(r.descr),MIN(r.uom),SUM(r.qty),MAX(g.orig),MIN(r.rate),SUM(r.amount),MIN(r.conv),MIN(r.cost),MIN(r.so),r.lot COLLATE DATABASE_DEFAULT,MIN(r.wh),MIN(r.terms),MIN(r.line_id),MIN(r.schedule_id),1,MIN(r.source_so_line)
FROM #RawDRItems r JOIN #DRGroupOrig g ON g.item=r.item COLLATE DATABASE_DEFAULT AND g.lot=r.lot COLLATE DATABASE_DEFAULT GROUP BY r.item COLLATE DATABASE_DEFAULT,r.lot COLLATE DATABASE_DEFAULT;
-- Null/empty/dash represent the same native lot; normalize before group construction.
IF EXISTS(SELECT 1 FROM #d GROUP BY item COLLATE DATABASE_DEFAULT,lot COLLATE DATABASE_DEFAULT HAVING COUNT(*)>1) OR EXISTS(SELECT 1 FROM #d WHERE qty<>ROUND(qty,2) OR CONVERT(decimal(38,7),CONVERT(decimal(22,2),qty)*CONVERT(decimal(22,12),rate))<>amount) BEGIN RAISERROR('Consolidated DR key or computed total does not reconcile.',16,1); RETURN; END;
DECLARE @integration varchar(50),@sourcewh varchar(140),@dt datetime,@ready bit,@tracked bit,@snap nvarchar(max),@prior nvarchar(max),@prevAction varchar(12),@action varchar(12),@lock int,@resource nvarchar(255),@err nvarchar(2048);
SET @integration='DeliveryNote_QC_LIVE'; SELECT @sourcewh=wh,@dt=dt FROM #h; SET @ready=0; SET @tracked=0;
IF EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName=@integration AND Enabled=1 AND SourceWarehouse=@sourcewh AND LegacyWarehouse=@wh AND CutoverDate<=@dt AND (PilotOrder IS NULL OR PilotOrder=@so)) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesOrder_QC_LIVE' AND DocumentNo=@so AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@so) SET @tracked=1;
SET @snap=@dr+'|'+CONVERT(nvarchar(max),(SELECT @so salesorder,@wh warehouse,@sm salesman,@terms terms,(SELECT dt,cust,po,addr,ship,nm,total FROM #h FOR XML RAW('header'),TYPE),(SELECT item,descr,uom,qty,orig,rate,amount,conv,lot,wh,line_id,schedule_id FROM #d ORDER BY item,lot,line_id FOR XML RAW('item'),TYPE),(SELECT * FROM #RawDRItems ORDER BY line_id FOR XML RAW('source_item'),TYPE) FOR XML RAW('dr'),TYPE));
SELECT @prior=SyncedSnapshot,@prevAction=LastAction FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo=@DeliveryNote AND Status='Synced';
IF @Post=0 BEGIN SELECT CASE WHEN @prior IS NULL AND EXISTS(SELECT 1 FROM dbo.tDRHed WHERE cDRNo=@dr) THEN 'UNTRACKED_COLLISION' WHEN @prior IS NULL THEN 'INSERT_PREVIEW' WHEN @prevAction='CANCEL' THEN 'CANCELLED_REVIEW' WHEN CONVERT(varbinary(max),@prior)=CONVERT(varbinary(max),@snap) THEN 'REPLAY_PREVIEW' ELSE 'UPDATE_PREVIEW' END EDIAction,@DeliveryNote DeliveryNote,@dr LegacyDR,@so SalesOrder,@wh Warehouse,total Total,@tracked TrackedSO,@ready PostingEnabled FROM #h; SELECT item,qty,rate,amount,schedule_id FROM #d; SELECT item,lot,COUNT(*) SourceLines,SUM(qty) SourceQty,SUM(amount) SourceAmount FROM #RawDRItems GROUP BY item,lot HAVING COUNT(*)>1; RETURN; END;
IF @ready<>1 OR @tracked<>1 BEGIN RAISERROR('Live DR posting disabled, exempt identity or untracked SO.',16,1); RETURN; END;
BEGIN TRY
BEGIN TRANSACTION;
SET @resource='EDI_LIVE_SAMPLE_SO_'+@so; EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000; IF @lock<0 RAISERROR('SO lock unavailable.',16,1);
SET @resource='EDI_LIVE_SAMPLE_DR_'+UPPER(@dr); EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000; IF @lock<0 RAISERROR('DR lock unavailable.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND Enabled=1 AND SourceWarehouse=@sourcewh AND LegacyWarehouse=@wh AND CutoverDate<=@dt AND (PilotOrder IS NULL OR PilotOrder=@so)) OR NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesOrder_QC_LIVE' AND DocumentNo=@so AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@so) RAISERROR('Live DR gate or SO ownership missing.',16,1);
IF EXISTS(SELECT 1 FROM dbo.V_qcprovso WHERE csono=@so) RAISERROR('Provincial/cross-company SO requires route review.',16,1);
IF (SELECT COUNT(*) FROM dbo.tSalesOrderHed h WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #h s WHERE h.cSONo=@so AND h.cCustCode=s.cust COLLATE DATABASE_DEFAULT AND h.cstatus IN ('APPROVED','ACTIVE','CLOSED'))<>1 RAISERROR('Matching tracked SO required.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo<>@DeliveryNote AND SyncedSnapshot IS NOT NULL AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@dr) RAISERROR('DR number belongs to another source.',16,1);
SET @prior=NULL; SET @prevAction=NULL; SELECT @prior=SyncedSnapshot,@prevAction=LastAction FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName=@integration AND DocumentNo=@DeliveryNote AND Status='Synced';
IF @prior IS NOT NULL
BEGIN
IF @prevAction NOT IN ('INSERT','UPDATE') OR LEFT(@prior,CHARINDEX('|',@prior+'|')-1)<>@dr OR (SELECT COUNT(*) FROM dbo.tDRHed h WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #h x WHERE h.cDRNo=@dr AND h.cSONo=@so AND h.cCustCode=x.cust COLLATE DATABASE_DEFAULT AND h.cWhouse=@wh AND h.cSMcode=@sm AND h.cuserid='EDI' AND h.cstatus IN ('SUBMITTED','ACTIVE','W/SI') AND h.dDRDate=x.dt)<>1 RAISERROR('Tracked DR identity/status differs.',16,1);

DECLARE @oldxml nvarchar(max),@xmlhandle int;
SET @oldxml=SUBSTRING(@prior,CHARINDEX('|',@prior)+1,LEN(@prior));
EXEC sp_xml_preparedocument @xmlhandle OUTPUT,@oldxml;
SELECT item,descr,uom,qty,orig,rate,amount,conv,lot,line_id,schedule_id INTO #olditems FROM OPENXML(@xmlhandle,'/dr/item',1) WITH(item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),orig decimal(28,9),rate decimal(28,12),amount decimal(28,9),conv decimal(28,9),lot varchar(140),line_id varchar(140),schedule_id varchar(140));
EXEC sp_xml_removedocument @xmlhandle;
IF NOT EXISTS(SELECT 1 FROM #olditems) OR (SELECT COUNT(*) FROM dbo.tDRDet WHERE cDRNo=@dr)<>(SELECT COUNT(*) FROM #olditems) OR EXISTS(SELECT 1 FROM #olditems x WHERE (SELECT COUNT(*) FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT AND d.cLoccode='-' AND d.cLotnumber=ISNULL(NULLIF(x.lot,''),'-') COLLATE DATABASE_DEFAULT AND d.norigqty=x.orig AND d.nconversion=x.conv AND d.nqty=x.qty AND d.nprice=x.rate AND d.ntotalamt=x.amount AND RTRIM(d.cProdDesc)=RTRIM(x.descr))<>1) RAISERROR('Existing DR differs from last EDI snapshot.',16,1);
IF EXISTS(SELECT 1 FROM #d x JOIN #olditems o ON x.item=o.item AND ISNULL(NULLIF(x.lot,''),'-')=ISNULL(NULLIF(o.lot,''),'-') WHERE x.uom<>o.uom OR x.conv<>o.conv) RAISERROR('Changed DR source line identity or original values require amendment review.',16,1);
IF CONVERT(varbinary(max),@prior)=CONVERT(varbinary(max),@snap)
BEGIN
IF EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cLotnumber=ISNULL(NULLIF(x.lot,''),'-') COLLATE DATABASE_DEFAULT AND d.nqty=x.qty AND d.nprice=x.rate AND d.ntotalamt=x.amount)) OR NOT EXISTS(SELECT 1 FROM dbo.tDRHed h CROSS JOIN #h x WHERE h.cDRNo=@dr AND h.nTerms=@terms AND ISNULL(RTRIM(h.cCustRefPO),'')=ISNULL(RTRIM(x.po),'')) RAISERROR('Unchanged source but live DR differs.',16,1);
COMMIT; SELECT 'SKIP' EDIAction,@dr LegacyDR; RETURN 10;
END;
IF EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cDRNo=@dr AND cstatus<>'CANCELLED') OR EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE DRNo=@dr AND cstatus<>'CANCELLED') OR EXISTS(SELECT 1 FROM dbo.tDRDet WHERE cDRNo=@dr AND ISNULL(nWTQty,0)<>0) OR EXISTS(SELECT 1 FROM dbo.tDRHed WHERE cDRNo=@dr AND cstatus NOT IN ('SUBMITTED','ACTIVE')) RAISERROR('DR has downstream transactions; use amendment review.',16,1);
IF EXISTS(SELECT 1 FROM (SELECT item COLLATE DATABASE_DEFAULT item,SUM(qty) qty FROM #d GROUP BY item COLLATE DATABASE_DEFAULT) x WHERE NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDet o WHERE o.cSONo=@so AND o.cProdCode=x.item AND o.dCloseSOBal IS NULL AND o.nqtyord-o.nqtydel+ISNULL((SELECT SUM(d.nqty) FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cProdCode=x.item),0)>=x.qty)) RAISERROR('Insufficient SO quantity for DR update.',16,1);
UPDATE h SET nTerms=@terms,cCustRefPO=x.po,cShipName=LEFT(x.nm,150),cdelto=LEFT(ISNULL(x.ship,''),100),cAddress=LEFT(x.addr,150),dmodidate=x.modified,cmodiby='EDI' FROM dbo.tDRHed h CROSS JOIN #h x WHERE h.cDRNo=@dr;
IF @@ROWCOUNT<>1 RAISERROR('DR header update mismatch.',16,1);

-- Native DRDetdel rejects already delivered DRs. Never bypass that rule.
IF EXISTS(SELECT 1 FROM dbo.tDRHed h WHERE h.cDRNo=@dr AND h.cstatus<>'SUBMITTED') AND EXISTS(SELECT 1 FROM #olditems o WHERE NOT EXISTS(SELECT 1 FROM #d x WHERE x.item=o.item AND ISNULL(NULLIF(x.lot,''),'-')=ISNULL(NULLIF(o.lot,''),'-'))) RAISERROR('Remove items only from submitted undelivered DR; use amendment after delivery.',16,1);
DECLARE @removedItem varchar(10),@removedLot varchar(10);
DECLARE removedItems CURSOR LOCAL FAST_FORWARD FOR SELECT d.cProdCode,d.cLotnumber FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cLoccode='-' AND NOT EXISTS(SELECT 1 FROM #d x WHERE x.item COLLATE DATABASE_DEFAULT=d.cProdCode AND ISNULL(NULLIF(x.lot,''),'-') COLLATE DATABASE_DEFAULT=d.cLotnumber) ORDER BY d.cProdCode,d.cLotnumber;
OPEN removedItems; FETCH NEXT FROM removedItems INTO @removedItem,@removedLot;
WHILE @@FETCH_STATUS=0 BEGIN
DELETE FROM dbo.tDRDet WHERE cDRNo=@dr AND cProdCode=@removedItem AND cLoccode='-' AND cLotnumber=@removedLot AND ISNULL(nWTQty,0)=0;
IF @@ROWCOUNT<>1 RAISERROR('Removed DR detail row mismatch.',16,1);
FETCH NEXT FROM removedItems INTO @removedItem,@removedLot;
END; CLOSE removedItems; DEALLOCATE removedItems;
DECLARE @uitem varchar(10),@ulot varchar(10),@udesc varchar(60),@uqty decimal(22,2),@urate decimal(28,12),@uuom varchar(6),@uorig decimal(22,2),@uconv decimal(22,2);
DECLARE upd CURSOR LOCAL FAST_FORWARD FOR SELECT item,ISNULL(NULLIF(lot,''),'-'),descr,qty,rate,uom,orig,conv FROM #d ORDER BY item,lot;
OPEN upd; FETCH NEXT FROM upd INTO @uitem,@ulot,@udesc,@uqty,@urate,@uuom,@uorig,@uconv;
WHILE @@FETCH_STATUS=0 BEGIN
IF NOT EXISTS(SELECT 1 FROM dbo.tDRDet WHERE cDRNo=@dr AND cProdCode=@uitem AND cLoccode='-' AND cLotnumber=@ulot)
INSERT dbo.tDRDet(cDRNo,cProdCode,cProdDesc,cUnit,nqty,norigqty,ncost,nprice,nqtyinpacks,nconversion,nOrigQTYDR,nWTQty,cloccode,cLotnumber) VALUES(@dr,@uitem,@udesc,@uuom,@uqty,@uorig,0,@urate,0,@uconv,@uqty,0,'-',@ulot);
ELSE UPDATE dbo.tDRDet SET cProdDesc=@udesc,nqty=@uqty,nprice=@urate,norigqty=@uorig WHERE cDRNo=@dr AND cProdCode=@uitem AND cloccode='-' AND cLotnumber=@ulot AND (nqty<>@uqty OR nprice<>@urate OR norigqty<>@uorig OR RTRIM(cProdDesc)<>RTRIM(@udesc));
FETCH NEXT FROM upd INTO @uitem,@ulot,@udesc,@uqty,@urate,@uuom,@uorig,@uconv;
END; CLOSE upd; DEALLOCATE upd;
SET @action='UPDATE';
END ELSE BEGIN
IF EXISTS(SELECT 1 FROM dbo.tDRHed WITH(UPDLOCK,HOLDLOCK) WHERE cDRNo=@dr) OR EXISTS(SELECT 1 FROM dbo.tDRDet WHERE cDRNo=@dr) OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cDRNo=@dr) RAISERROR('Untracked DR or orphan records.',16,1);
IF EXISTS(SELECT 1 FROM (SELECT item COLLATE DATABASE_DEFAULT item,SUM(qty) qty FROM #d GROUP BY item COLLATE DATABASE_DEFAULT) x WHERE NOT EXISTS(SELECT 1 FROM dbo.tSalesOrderDet o WHERE o.cSONo=@so AND o.cProdCode=x.item AND o.dCloseSOBal IS NULL AND o.nqtyord-o.nqtydel>=x.qty)) RAISERROR('Insufficient SO quantity.',16,1);
INSERT dbo.tDRHed(cDRNo,dDRDate,cWhouse,cCustCode,nTerms,cCustRefPO,cSONo,cSMcode,cstatus,dentry,cuserid,dmodidate,cmodiby,cshipto,cShipName,cdelto,printed,dTagAsActive,cAddress)
SELECT dr,dt,@wh,cust,@terms,po,@so,@sm,'SUBMITTED',created,'EDI',modified,'EDI',cust,LEFT(nm,150),LEFT(ISNULL(ship,''),100),'NO',modified,LEFT(addr,150) FROM #h;
DECLARE @item varchar(10),@lot varchar(10),@desc varchar(60),@uom varchar(6),@qty decimal(22,2),@orig decimal(22,2),@rate decimal(28,12),@conv decimal(22,2);
DECLARE lines CURSOR LOCAL FAST_FORWARD FOR SELECT item,ISNULL(NULLIF(lot,''),'-'),descr,uom,qty,orig,rate,conv FROM #d ORDER BY item,lot;
OPEN lines; FETCH NEXT FROM lines INTO @item,@lot,@desc,@uom,@qty,@orig,@rate,@conv;
WHILE @@FETCH_STATUS=0 BEGIN
INSERT dbo.tDRDet(cDRNo,cProdCode,cProdDesc,cUnit,nqty,norigqty,ncost,nprice,nqtyinpacks,nconversion,nOrigQTYDR,nWTQty,cloccode,cLotnumber) VALUES(@dr,@item,@desc,@uom,@qty,@orig,0,@rate,0,@conv,@qty,0,'-',@lot);
FETCH NEXT FROM lines INTO @item,@lot,@desc,@uom,@qty,@orig,@rate,@conv;
END; CLOSE lines; DEALLOCATE lines;
SET @action='INSERT';
END;
IF (SELECT COUNT(*) FROM dbo.tDRDet WHERE cDRNo=@dr)<>(SELECT COUNT(*) FROM #d) OR EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cLotnumber=ISNULL(NULLIF(x.lot,''),'-') COLLATE DATABASE_DEFAULT AND d.nqty=x.qty AND d.nprice=x.rate AND d.ntotalamt=x.amount)) RAISERROR('Native DR detail result mismatch.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName=@integration AND DocumentNo=@DeliveryNote) UPDATE dbo.tEDITransaction SET SyncedSnapshot=@snap,LastAction=@action,Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),ErrorMessage=NULL,RetryCount=0 WHERE IntegrationName=@integration AND DocumentNo=@DeliveryNote;
ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES(@integration,@DeliveryNote,@snap,@action,'Synced',GETDATE(),GETDATE(),0);
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES(@integration,@DeliveryNote,@action,'Synced',GETDATE(),'Native trigger-backed DR transfer');
COMMIT; SELECT @action EDIAction,@dr LegacyDR; RETURN 10;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END