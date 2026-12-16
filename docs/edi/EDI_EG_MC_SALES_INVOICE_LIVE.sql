CREATE PROCEDURE dbo.sp_EDI_EG_SalesInvoice_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @SalesInvoice varchar(140), @Post bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON; SET ARITHABORT ON;
IF @SalesInvoice IS NULL OR @SalesInvoice LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid document',16,1); RETURN; END;
CREATE TABLE #h(si varchar(140),dr varchar(140),cust varchar(140),company varchar(140),dt datetime,created datetime,modified datetime,po varchar(140),addr varchar(1000),currency varchar(20),exrate decimal(28,9),total decimal(28,9),grand decimal(28,9),tax decimal(28,9),discount decimal(28,9),ds int,ret int,opening varchar(10),wh varchar(140),terms int,pos int);
CREATE TABLE #d(item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),conv decimal(28,9),rate decimal(28,12),amount decimal(28,9),disc decimal(28,9),dr varchar(140),wh varchar(140),source_dn varchar(140),source_line varchar(140),source_dn_line varchar(140),edi_stock_uom varchar(140),edi_stock_qty decimal(28,9));
DECLARE @r nvarchar(max),@q nvarchar(max),@si varchar(10),@dr varchar(10),@sm char(2),@wh char(5),@ds int;
SET @r=N'SELECT s.custom_invoice_number,s.custom_delivery_number,c.custom_legacy_mc_code,s.company,s.posting_date,s.creation,s.modified,s.po_no,CAST(LEFT(s.address_display,1000) AS CHAR(1000)),s.currency,s.conversion_rate,s.total,s.grand_total,s.total_taxes_and_charges,s.discount_amount,s.docstatus,s.is_return,s.is_opening,s.set_warehouse,(SELECT MAX(p.credit_days) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=s.name AND p.parenttype=''Sales Invoice''),s.is_pos FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice'+NCHAR(96)+N' s LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@SalesInvoice+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')'; INSERT #h EXEC sp_executesql @q;
SET @r=N'SELECT i.item_code,CAST(LEFT(i.item_name,500) AS CHAR(500)),i.uom,i.qty,i.conversion_factor,i.rate,i.amount,i.discount_percentage,d.custom_dr_number,i.warehouse,i.delivery_note,i.name,i.dn_detail,i.stock_uom,i.stock_qty FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice Item'+NCHAR(96)+N' i LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent='''+@SalesInvoice+''' ORDER BY i.idx';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')'; INSERT #d EXEC sp_executesql @q;
-- EDI stock-unit normalization before legacy validation and consolidation.
IF EXISTS(SELECT 1 FROM #d d WHERE d.conv IS NULL OR d.conv<=0 OR d.edi_stock_qty IS NULL OR d.qty IS NULL OR NULLIF(LTRIM(RTRIM(d.edi_stock_uom)),'') IS NULL OR NULLIF(LTRIM(RTRIM(d.uom)),'') IS NULL OR d.rate IS NULL OR d.amount IS NULL OR d.qty<=0 OR d.edi_stock_qty<=0 OR ABS(d.qty*d.conv-d.edi_stock_qty)>0.000001 OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' AND NULLIF(RTRIM(m.cunit),'') IS NOT NULL)=0 OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE')<>1) BEGIN RAISERROR('Invalid stock conversion or legacy item unit mapping.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d d JOIN dbo.tfgmastfile m ON m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' WHERE UPPER(RTRIM(d.edi_stock_uom)) COLLATE DATABASE_DEFAULT<>UPPER(RTRIM(m.cunit)) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('PC','PCS') AND UPPER(RTRIM(m.cunit)) IN ('PC','PCS')) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('PCK','PKS') AND UPPER(RTRIM(m.cunit)) IN ('PCK','PKS')) AND NOT (UPPER(RTRIM(d.edi_stock_uom)) IN ('KG','KGS') AND UPPER(RTRIM(m.cunit)) IN ('KG','KGS'))) BEGIN RAISERROR('ERP Stock UOM and legacy master unit differ; review required.',16,1); RETURN; END;
UPDATE d SET uom=RTRIM(m.cunit),qty=d.edi_stock_qty,rate=d.rate/NULLIF(d.conv,0),conv=1 FROM #d d JOIN dbo.tfgmastfile m ON m.cProdCode=d.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE';
ALTER TABLE #d DROP COLUMN edi_stock_uom,edi_stock_qty;

IF (SELECT COUNT(*) FROM #h)<>1 OR NOT EXISTS(SELECT 1 FROM #d) OR EXISTS(SELECT 1 FROM #h WHERE ds<>1 OR ret<>0 OR opening<>'No' OR company<>'Multiplast Corporation' OR currency<>'PHP' OR exrate<>1 OR tax<>0 OR discount<>0 OR ISNULL(LEN(si),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(dr),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR LEN(ISNULL(po,''))>20 OR terms IS NULL OR pos<>0) BEGIN RAISERROR('Unsupported SI header',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d WHERE ISNULL(LEN(item),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(uom),0) NOT BETWEEN 1 AND 6 OR LEN(descr)>60 OR qty<=0 OR conv<>1 OR disc<>0 OR ABS(qty*rate-amount)>.01) BEGIN RAISERROR('Unsupported SI detail',16,1); RETURN; END;
SELECT @si=si,@dr=dr,@ds=ds FROM #h;
DECLARE @routeSourceFG varchar(140); SELECT @routeSourceFG=wh FROM #h;
EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@routeSourceFG,@LegacyWarehouse=@wh OUTPUT;
SELECT @sm=MAX(m.cSMcode) FROM dbo.MCustomer m JOIN #h h ON m.cCustCode=h.cust COLLATE DATABASE_DEFAULT;
IF @wh IS NULL OR @sm IS NULL OR EXISTS(SELECT 1 FROM #d d CROSS JOIN #h h WHERE ISNULL(d.wh,'')<>h.wh OR ISNULL(d.dr,'')<>h.dr) OR EXISTS(SELECT 1 FROM #h WHERE ABS(grand-(SELECT SUM(amount) FROM #d))>.01) BEGIN RAISERROR('Mapping, DR reference or totals invalid',16,1); RETURN; END;

IF @Post IS NULL OR @@TRANCOUNT<>0 OR @SalesInvoice NOT LIKE 'ACC-SINV-%' OR EXISTS(SELECT 1 FROM #h WHERE grand<=0 OR grand<>ROUND(grand,2)) OR EXISTS(SELECT 1 FROM #d WHERE qty<>ROUND(qty,2) OR amount<>ROUND(amount,2)) BEGIN RAISERROR('Unsupported live invoice identity, totals, precision or duplicate item.',16,1); RETURN; END;
IF (SELECT COUNT(*) FROM dbo.MCustomer m JOIN #h h ON m.cCustCode=h.cust COLLATE DATABASE_DEFAULT)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMcode=@sm) OR NOT EXISTS(SELECT 1 FROM dbo.SystemData WHERE cWhouse=@wh) OR EXISTS(SELECT 1 FROM #d d WHERE NOT EXISTS(SELECT 1 FROM dbo.tFGMastFile f WHERE f.cProdCode=d.item COLLATE DATABASE_DEFAULT AND f.cstatus<>'INACTIVE')) BEGIN RAISERROR('Invalid legacy master mapping.',16,1); RETURN; END;

-- Consolidate by item (one item per invoice); preserve all source line identities.
IF EXISTS(SELECT 1 FROM #d WHERE ISNULL(source_line,'')='' OR ISNULL(source_dn,'')='') OR EXISTS(SELECT 1 FROM #d GROUP BY source_line HAVING COUNT(*)<>1) OR EXISTS(SELECT 1 FROM #d GROUP BY item COLLATE DATABASE_DEFAULT HAVING MIN(uom)<>MAX(uom) OR MIN(rate)<>MAX(rate) OR MIN(conv)<>MAX(conv) OR MIN(source_dn)<>MAX(source_dn)) BEGIN RAISERROR('Ambiguous SI line or mixed unit/price in consolidated item.',16,1); RETURN; END;
SELECT * INTO #RawSIItems FROM #d;
DELETE FROM #d;
INSERT #d(item,descr,uom,qty,conv,rate,amount,disc,dr,wh,source_dn,source_line,source_dn_line)
SELECT item COLLATE DATABASE_DEFAULT,MIN(descr),MIN(uom),SUM(qty),MIN(conv),MIN(rate),SUM(amount),MIN(disc),MIN(dr),MIN(wh),MIN(source_dn),MIN(source_line),MIN(source_dn_line) FROM #RawSIItems GROUP BY item COLLATE DATABASE_DEFAULT;
IF EXISTS(SELECT 1 FROM #d WHERE qty<>ROUND(qty,2) OR ABS(qty*rate-amount)>.005 OR ABS(rate)>=1000000) BEGIN RAISERROR('Consolidated SI quantity, rate or total cannot be represented.',16,1); RETURN; END;
DECLARE @snap nvarchar(max),@prior nvarchar(max),@lock int,@err nvarchar(2048),@resource nvarchar(255),@ready bit,@drMatch bit,@same bit,@sourceDN varchar(140),@trackedDR bit,@prevAction varchar(12);
SET @snap=CONVERT(nvarchar(10),@si)+N'|'+CONVERT(nvarchar(max),(SELECT @wh warehouse,@sm salesman,(SELECT si,dr,cust,company,dt,created,po,addr,currency,exrate,total,grand,tax,discount,ds,ret,opening,wh,terms,pos FROM #h FOR XML RAW('header'),TYPE),(SELECT * FROM #d ORDER BY item,descr,qty,rate,amount FOR XML RAW('item'),TYPE),(SELECT * FROM #RawSIItems ORDER BY source_line FOR XML RAW('source_item'),TYPE) FOR XML RAW('snapshot'),TYPE));
IF (SELECT COUNT(DISTINCT source_dn) FROM #d)<>1 OR EXISTS(SELECT 1 FROM #d WHERE ISNULL(source_dn,'')='') BEGIN RAISERROR('Unique source Delivery Note required.',16,1); RETURN; END;
SELECT @sourceDN=MAX(source_dn) FROM #d;
SET @trackedDR=0;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='DeliveryNote_MC_LIVE' AND DocumentNo=@sourceDN AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@dr) SET @trackedDR=1;
SET @resource='EDI_LIVE_SAMPLE_DR_'+UPPER(@dr);
SET @drMatch=0; SET @ready=0; SET @same=0;
IF EXISTS(SELECT 1 FROM dbo.tEDISettings s CROSS JOIN #h h WHERE s.IntegrationName='SalesInvoice_MC_LIVE' AND s.Enabled=1 AND h.dt>=s.CutoverDate AND s.SourceWarehouse=h.wh COLLATE DATABASE_DEFAULT AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tDRHed d WHERE d.cDRNo=@dr AND d.cSONo=s.PilotOrder))) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
IF (SELECT COUNT(*) FROM dbo.tDRHed d CROSS JOIN #h h WHERE d.cDRNo=@dr AND d.cCustCode=h.cust COLLATE DATABASE_DEFAULT AND d.cSMCode=@sm AND d.cWhouse=@wh AND d.cstatus IN ('SUBMITTED','ACTIVE'))=1
AND NOT EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT GROUP BY d.cProdCode,d.cUnit HAVING SUM(d.nqty)=x.qty AND SUM(d.ntotalamt)=x.amount))
AND NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND NOT EXISTS(SELECT 1 FROM #d x WHERE x.item COLLATE DATABASE_DEFAULT=d.cProdCode AND x.uom COLLATE DATABASE_DEFAULT=d.cUnit)) SET @drMatch=1;
IF @Post=0 BEGIN
 SELECT 'PREVIEW' EDIAction,@SalesInvoice SourceInvoice,@si LegacySI,@dr LegacyDR,@wh LegacyWarehouse,@sm Salesman,grand InvoiceTotal,CONVERT(decimal(22,2),grand) InitialHeaderAmount,@drMatch MatchingLiveDR,@trackedDR TrackedLiveDR,@ready PostingEnabled,(SELECT COUNT(*) FROM dbo.tSIHed WHERE cSINo=@si) ExistingLiveSI FROM #h;
 SELECT item,qty,rate,amount FROM #d; SELECT item,COUNT(*) SourceLines,SUM(qty) SourceQty,SUM(amount) SourceAmount FROM #RawSIItems GROUP BY item HAVING COUNT(*)>1; RETURN;
END;
IF @ready<>1 OR @trackedDR<>1 BEGIN RAISERROR('Live invoice posting disabled, identity exempt or untracked DR.',16,1); RETURN; END;
BEGIN TRY
 BEGIN TRANSACTION;
 EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('DR lock unavailable.',16,1);
 SET @resource='EDI_LIVE_SI_'+UPPER(@si);
 EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('SI lock unavailable.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings s WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #h h WHERE s.IntegrationName='SalesInvoice_MC_LIVE' AND s.Enabled=1 AND h.dt>=s.CutoverDate AND s.SourceWarehouse=h.wh COLLATE DATABASE_DEFAULT AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tDRHed d WHERE d.cDRNo=@dr AND d.cSONo=s.PilotOrder))) RAISERROR('Live invoice posting disabled.',16,1);
 IF (SELECT COUNT(*) FROM dbo.tDRHed d WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #h h WHERE d.cDRNo=@dr AND d.cCustCode=h.cust COLLATE DATABASE_DEFAULT AND d.cSMCode=@sm AND d.cWhouse=@wh AND d.cstatus IN ('SUBMITTED','ACTIVE'))<>1 OR @drMatch<>1 OR EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WITH(UPDLOCK,HOLDLOCK) WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT GROUP BY d.cProdCode,d.cUnit HAVING SUM(d.nqty)=x.qty AND SUM(d.ntotalamt)=x.amount)) OR EXISTS(SELECT 1 FROM dbo.tDRDet d WITH(UPDLOCK,HOLDLOCK) WHERE d.cDRNo=@dr AND NOT EXISTS(SELECT 1 FROM #d x WHERE x.item COLLATE DATABASE_DEFAULT=d.cProdCode AND x.uom COLLATE DATABASE_DEFAULT=d.cUnit)) RAISERROR('Matching live DR required.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='DeliveryNote_MC_LIVE' AND DocumentNo=@sourceDN AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@dr) RAISERROR('Tracked delivery ownership missing.',16,1);
 SELECT @prior=SyncedSnapshot,@prevAction=LastAction FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesInvoice_MC_LIVE' AND DocumentNo=@SalesInvoice AND Status='Synced';
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_MC_LIVE' AND DocumentNo<>@SalesInvoice AND SyncedSnapshot IS NOT NULL AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) RAISERROR('Invoice number owned by another source.',16,1);
 IF (SELECT COUNT(*) FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND h.cDRNo=@dr AND h.cCustCode=x.cust COLLATE DATABASE_DEFAULT AND h.cSMCode=@sm AND h.cWHCode=@wh AND h.cSItype='CH' AND h.cstatus='ACTIVE' AND h.nSIAmt=x.grand AND h.dSIDate=x.dt AND h.nterms=x.terms)=1 AND (SELECT COUNT(*) FROM dbo.tSIDet WHERE cSINo=@si)=(SELECT COUNT(*) FROM #d) AND NOT EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tSIDet d WHERE d.cSINo=@si AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT AND d.nqty=x.qty AND d.nsrp=x.rate AND d.ntotal=x.amount)) SET @same=1;

 IF @prior IS NOT NULL BEGIN
 IF @prevAction NOT IN ('INSERT','UPDATE') OR LEFT(@prior,CHARINDEX('|',@prior+'|')-1)<>@si RAISERROR('Invalid invoice ownership history.',16,1);
 DECLARE @oldxml nvarchar(max),@xmlhandle int,@oldgrand decimal(28,9),@newitemtotal decimal(28,9),@financial bit;
 SET @oldxml=SUBSTRING(@prior,CHARINDEX('|',@prior)+1,LEN(@prior));
 EXEC sp_xml_preparedocument @xmlhandle OUTPUT,@oldxml;
 SELECT item,descr,uom,qty,conv,rate,amount,disc,dr,wh,source_dn INTO #olditems FROM OPENXML(@xmlhandle,'/snapshot/item',1) WITH(item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),conv decimal(28,9),rate decimal(28,12),amount decimal(28,9),disc decimal(28,9),dr varchar(140),wh varchar(140),source_dn varchar(140));
 SELECT si,dr,cust,company,dt,created,po,addr,currency,exrate,total,grand,tax,discount,ds,ret,opening,wh,terms,pos INTO #oldheader FROM OPENXML(@xmlhandle,'/snapshot/header',1) WITH(si varchar(140),dr varchar(140),cust varchar(140),company varchar(140),dt datetime,created datetime,po varchar(140),addr varchar(1000),currency varchar(20),exrate decimal(28,9),total decimal(28,9),grand decimal(28,9),tax decimal(28,9),discount decimal(28,9),ds int,ret int,opening varchar(10),wh varchar(140),terms int,pos int);
 EXEC sp_xml_removedocument @xmlhandle;
 IF (SELECT COUNT(*) FROM #oldheader)<>1 OR NOT EXISTS(SELECT 1 FROM #olditems) OR EXISTS(SELECT 1 FROM #oldheader o CROSS JOIN #h x WHERE o.si<>x.si OR o.dr<>x.dr OR o.cust<>x.cust OR o.company<>x.company OR o.dt<>x.dt OR o.created<>x.created OR o.wh<>x.wh OR o.currency<>x.currency OR o.exrate<>x.exrate OR o.tax<>x.tax OR o.discount<>x.discount OR o.terms<>x.terms OR o.ds<>x.ds OR o.ret<>x.ret OR o.opening<>x.opening OR o.pos<>x.pos) RAISERROR('Changed immutable invoice fields require amendment review.',16,1);
 SELECT @oldgrand=grand FROM #oldheader;
 IF (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #oldheader o WHERE h.cSINo=@si AND h.cDRNo=@dr AND h.cCustCode=o.cust COLLATE DATABASE_DEFAULT AND h.cSMCode=@sm AND h.cWHCode=@wh AND h.cSItype='CH' AND h.cstatus='ACTIVE' AND h.nSIAmt=o.grand AND h.dSIDate=o.dt AND h.nterms=o.terms AND h.cuserid='EDI' AND h.nrate=o.exrate AND h.nDiscnt=0 AND h.nprcntevat=0 AND ISNULL(h.isFOB,0)=0 AND ISNULL(RTRIM(h.cCustRefPO),'')=ISNULL(RTRIM(o.po),'') AND ISNULL(RTRIM(h.cAddress),'')=ISNULL(RTRIM(LEFT(o.addr,100)),''))<>1 OR (SELECT COUNT(*) FROM dbo.tSIDet WHERE cSINo=@si)<>(SELECT COUNT(*) FROM #olditems) OR EXISTS(SELECT 1 FROM #olditems o WHERE (SELECT COUNT(*) FROM dbo.tSIDet d WHERE d.cSINo=@si AND d.cProdCode=o.item COLLATE DATABASE_DEFAULT AND d.cUnit=o.uom COLLATE DATABASE_DEFAULT AND d.nqty=o.qty AND d.nsrp=o.rate AND d.ntotal=o.amount AND RTRIM(d.cProdDesc)=RTRIM(o.descr) AND d.nconversion=o.conv AND d.ndiscnt=0)<>1) RAISERROR('Existing invoice differs from last EDI snapshot.',16,1);
 IF EXISTS(SELECT 1 FROM #d d JOIN #olditems o ON o.item=d.item WHERE d.uom<>o.uom OR d.conv<>o.conv OR ISNULL(d.source_dn,'')<>ISNULL(o.source_dn,'')) RAISERROR('Changed invoice unit or original DN identity requires amendment review.',16,1);
 IF CONVERT(varbinary(max),@prior)=CONVERT(varbinary(max),@snap) BEGIN COMMIT; SELECT 'SKIP' EDIAction,@si LegacySI; RETURN 10; END;
 SET @financial=0;
 IF EXISTS(SELECT item,descr,uom,qty,conv,rate,amount FROM #olditems EXCEPT SELECT item,descr,uom,qty,conv,rate,amount FROM #d) OR EXISTS(SELECT item,descr,uom,qty,conv,rate,amount FROM #d EXCEPT SELECT item,descr,uom,qty,conv,rate,amount FROM #olditems) SET @financial=1;
 IF @financial=1 AND (EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='SI' AND cDocNo=@si) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cDocType='SI' AND cDocNo=@si) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE DRNo=@dr AND cstatus<>'CANCELLED') OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si AND (nPaidAmt<>0 OR nPDCamt<>0 OR nEVAT<>0))) RAISERROR('Resolve invoice applications/returns before item changes.',16,1);
 IF @financial=1 BEGIN
 SELECT @newitemtotal=ISNULL(SUM(d.amount),0) FROM #d d WHERE NOT EXISTS(SELECT 1 FROM #olditems o WHERE o.item=d.item);
 DECLARE @removedItem varchar(10),@removedRate decimal(28,12);
 DECLARE removedItems CURSOR LOCAL FAST_FORWARD FOR SELECT d.cProdCode,d.nsrp FROM dbo.tSIDet d WHERE d.cSINo=@si AND NOT EXISTS(SELECT 1 FROM #d x WHERE x.item COLLATE DATABASE_DEFAULT=d.cProdCode) ORDER BY d.cProdCode,d.nsrp;
 OPEN removedItems; FETCH NEXT FROM removedItems INTO @removedItem,@removedRate;
 WHILE @@FETCH_STATUS=0 BEGIN
 DELETE FROM dbo.tSIDet WHERE cSINo=@si AND cProdCode=@removedItem AND nsrp=@removedRate;
 IF @@ROWCOUNT<>1 RAISERROR('Removed SI detail row mismatch.',16,1);
 FETCH NEXT FROM removedItems INTO @removedItem,@removedRate;
 END; CLOSE removedItems; DEALLOCATE removedItems;
 DECLARE @uitem varchar(10),@udesc varchar(60),@uuom varchar(6),@uqty decimal(22,2),@uconv decimal(22,2),@urate decimal(28,12),@uamt decimal(22,2);
 DECLARE upd CURSOR LOCAL FAST_FORWARD FOR SELECT item,descr,uom,qty,conv,rate,amount FROM #d ORDER BY item;
 OPEN upd; FETCH NEXT FROM upd INTO @uitem,@udesc,@uuom,@uqty,@uconv,@urate,@uamt;
 WHILE @@FETCH_STATUS=0 BEGIN
 IF NOT EXISTS(SELECT 1 FROM dbo.tSIDet WHERE cSINo=@si AND cProdCode=@uitem)
 INSERT dbo.tSIDet(cSINo,cprodcode,cproddesc,cunit,nqty,nsrp,ndiscnt,ncost,ntotal,nsrpadj,nconversion,nStdPrice,nLowestPrice,nqtyinpacks,nAmount,nPrice) VALUES(@si,@uitem,@udesc,@uuom,@uqty,@urate,0,0,@uamt,0,@uconv,0,0,0,0,0);
 ELSE UPDATE dbo.tSIDet SET cProdDesc=@udesc,nqty=@uqty,nsrp=@urate,ntotal=@uamt WHERE cSINo=@si AND cProdCode=@uitem AND (nqty<>@uqty OR nsrp<>@urate OR ntotal<>@uamt OR RTRIM(cProdDesc)<>RTRIM(@udesc));
 FETCH NEXT FROM upd INTO @uitem,@udesc,@uuom,@uqty,@uconv,@urate,@uamt;
 END; CLOSE upd; DEALLOCATE upd;
 -- MC native SIDETINS does not populate header total. Map the ERP source total only after verifying the native DELETE/UPDATE result plus new source lines.
 IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND ABS(h.nSIAmt+@newitemtotal-x.grand)<.005) RAISERROR('MC native detail delta differs from source total.',16,1);
 IF @newitemtotal<>0 UPDATE h SET nSIAmt=x.grand FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND h.cstatus='ACTIVE';
 IF (SELECT COUNT(*) FROM dbo.tSIDet WHERE cSINo=@si)<>(SELECT COUNT(*) FROM #d) OR EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tSIDet d WHERE d.cSINo=@si AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT AND d.nqty=x.qty AND d.nsrp=x.rate AND d.ntotal=x.amount)) OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND ABS(h.nSIAmt-x.grand)<.005 AND h.nPaidAmt=0 AND h.nPDCamt=0 AND h.nEVAT=0) RAISERROR('Native invoice detail delta result mismatch.',16,1);
 END;
 UPDATE h SET cCustRefPO=x.po,cAddress=LEFT(x.addr,100),dmodidate=x.modified,cmodiby='EDI' FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND h.cstatus='ACTIVE';
 IF @@ROWCOUNT<>1 RAISERROR('Invoice header update mismatch.',16,1);
 UPDATE dbo.tEDITransaction SET SyncedSnapshot=@snap,LastAction='UPDATE',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='SalesInvoice_MC_LIVE' AND DocumentNo=@SalesInvoice;
 IF @@ROWCOUNT<>1 RAISERROR('Tracking update mismatch.',16,1);
 INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('SalesInvoice_MC_LIVE',@SalesInvoice,'UPDATE','Synced',GETDATE(),'Native trigger-backed invoice differential update');
 COMMIT; SELECT 'UPDATE' EDIAction,@si LegacySI; RETURN 10; END;
 IF EXISTS(SELECT 1 FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@si OR (cDRNO=@dr AND cstatus<>'CANCELLED')) OR EXISTS(SELECT 1 FROM dbo.tSIDet WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='SI' AND cDocNo=@si) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cDocType='SI' AND cDocNo=@si) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSINo=@si) RAISERROR('Live number/DR collision or orphan application.',16,1);
 INSERT dbo.tSIHed(cSINO,dSIDate,cSItype,cCustRefPO,cWHCode,cCustCode,cAddress,cSMcode,nterms,cDRNO,nDiscnt,cCurrency,nrate,nprcntevat,nSItrueamt,nSIAmt,isFOB,nFob,nEVAT,nPaidAmt,npdcamt,cstatus,dentry,cuserid,dmodidate,cmodiby,printed)
 SELECT si,dt,'CH',po,@wh,cust,LEFT(addr,100),@sm,terms,dr,0,'P',exrate,0,0,grand,0,0,0,0,0,'ACTIVE',created,'EDI',modified,'EDI','NO' FROM #h;
 SELECT IDENTITY(int,1,1) AS rownum,* INTO #lines FROM #d;
 DECLARE @i int,@last int; SELECT @i=MIN(rownum),@last=MAX(rownum) FROM #lines;
 WHILE @i<=@last BEGIN
 INSERT dbo.tSIDet(cSINo,cprodcode,cproddesc,cunit,nqty,nsrp,ndiscnt,ncost,ntotal,nsrpadj,nconversion,nStdPrice,nLowestPrice,nqtyinpacks,nAmount,nPrice)
 SELECT @si,item,descr,uom,qty,rate,0,0,amount,0,conv,0,0,0,0,0 FROM #lines WHERE rownum=@i;
 SET @i=@i+1; END;
 IF (SELECT COUNT(*) FROM dbo.tSIDet WHERE cSINo=@si)<>(SELECT COUNT(*) FROM #d) OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND h.nSIAmt=x.grand AND h.nPaidAmt=0 AND h.nPDCamt=0 AND h.nEVAT=0 AND h.cstatus='ACTIVE') RAISERROR('Native invoice result mismatch.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_MC_LIVE' AND DocumentNo=@SalesInvoice) UPDATE dbo.tEDITransaction SET SyncedSnapshot=@snap,LastAction='INSERT',Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='SalesInvoice_MC_LIVE' AND DocumentNo=@SalesInvoice;
 ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('SalesInvoice_MC_LIVE',@SalesInvoice,@snap,'INSERT','Synced',GETDATE(),GETDATE(),0);
 INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('SalesInvoice_MC_LIVE',@SalesInvoice,'INSERT','Synced',GETDATE(),'Native trigger-backed invoice posting');
 COMMIT; SELECT 'INSERT' EDIAction,@si LegacySI; RETURN 10;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END