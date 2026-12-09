CREATE PROCEDURE dbo.sp_EDI_SalesInvoice_Live @SalesInvoice varchar(140), @Post bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON; SET ARITHABORT ON;
IF @SalesInvoice IS NULL OR @SalesInvoice LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid document',16,1); RETURN; END;
CREATE TABLE #h(si varchar(140),dr varchar(140),cust varchar(140),company varchar(140),dt datetime,created datetime,modified datetime,po varchar(140),addr varchar(1000),currency varchar(20),exrate decimal(28,9),total decimal(28,9),grand decimal(28,9),tax decimal(28,9),discount decimal(28,9),ds int,ret int,opening varchar(10),wh varchar(140),terms int,pos int);
CREATE TABLE #d(item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),conv decimal(28,9),rate decimal(28,12),amount decimal(28,9),disc decimal(28,9),dr varchar(140),wh varchar(140));
DECLARE @r nvarchar(max),@q nvarchar(max),@si varchar(10),@dr varchar(10),@sm char(2),@wh char(5),@ds int;
SET @r=N'SELECT s.custom_invoice_number,s.custom_delivery_number,c.custom_legacy_qc_code,s.company,s.posting_date,s.creation,s.modified,s.po_no,CAST(LEFT(s.address_display,1000) AS CHAR(1000)),s.currency,s.conversion_rate,s.total,s.grand_total,s.total_taxes_and_charges,s.discount_amount,s.docstatus,s.is_return,s.is_opening,s.set_warehouse,(SELECT MAX(p.credit_days) FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=s.name AND p.parenttype=''Sales Invoice''),s.is_pos FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice'+NCHAR(96)+N' s LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@SalesInvoice+'''';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')'; INSERT #h EXEC sp_executesql @q;
SET @r=N'SELECT i.item_code,CAST(LEFT(i.item_name,500) AS CHAR(500)),i.uom,i.qty,i.conversion_factor,i.rate,i.amount,i.discount_percentage,d.custom_dr_number,i.warehouse FROM '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice Item'+NCHAR(96)+N' i LEFT JOIN '+NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96)+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent='''+@SalesInvoice+''' ORDER BY i.idx';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')'; INSERT #d EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)<>1 OR NOT EXISTS(SELECT 1 FROM #d) OR EXISTS(SELECT 1 FROM #h WHERE ds<>1 OR ret<>0 OR opening<>'No' OR company<>'QC Styropackaging Corporation' OR currency<>'PHP' OR exrate<>1 OR tax<>0 OR discount<>0 OR ISNULL(LEN(si),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(dr),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR LEN(ISNULL(po,''))>20 OR terms IS NULL OR pos<>0) BEGIN RAISERROR('Unsupported SI header',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d WHERE ISNULL(LEN(item),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(uom),0) NOT BETWEEN 1 AND 6 OR LEN(descr)>60 OR qty<=0 OR conv<>1 OR disc<>0 OR ABS(qty*rate-amount)>.01) BEGIN RAISERROR('Unsupported SI detail',16,1); RETURN; END;
SELECT @si=si,@dr=dr,@ds=ds FROM #h;
SELECT @wh=CASE wh WHEN 'FG - EDSA' THEN 'QCEDS' WHEN 'FG - Guyong' THEN 'GUYON' WHEN 'FG - Sta. Clara' THEN 'STCLA' ELSE NULL END FROM #h;
SELECT @sm=MAX(m.cSMcode) FROM dbo.MCustomer m JOIN #h h ON m.cCustCode=h.cust COLLATE DATABASE_DEFAULT;
IF @wh IS NULL OR @sm IS NULL OR EXISTS(SELECT 1 FROM #d d CROSS JOIN #h h WHERE ISNULL(d.wh,'')<>h.wh OR ISNULL(d.dr,'')<>h.dr) OR EXISTS(SELECT 1 FROM #h WHERE ABS(grand-(SELECT SUM(amount) FROM #d))>.01) BEGIN RAISERROR('Mapping, DR reference or totals invalid',16,1); RETURN; END;

IF @Post IS NULL OR @@TRANCOUNT<>0 OR @SalesInvoice NOT LIKE 'ACC-SINV-%' OR EXISTS(SELECT 1 FROM #h WHERE grand<=0 OR grand<>ROUND(grand,2)) OR EXISTS(SELECT 1 FROM #d WHERE qty<>ROUND(qty,2) OR amount<>ROUND(amount,2)) OR EXISTS(SELECT 1 FROM #d GROUP BY item COLLATE DATABASE_DEFAULT HAVING COUNT(*)>1) BEGIN RAISERROR('Unsupported live invoice identity, totals, precision or duplicate item.',16,1); RETURN; END;
IF (SELECT COUNT(*) FROM dbo.MCustomer m JOIN #h h ON m.cCustCode=h.cust COLLATE DATABASE_DEFAULT)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.MSalesMan WHERE cSMcode=@sm) OR NOT EXISTS(SELECT 1 FROM dbo.SystemData WHERE cWhouse=@wh) OR EXISTS(SELECT 1 FROM #d d WHERE NOT EXISTS(SELECT 1 FROM dbo.tFGMastFile f WHERE f.cProdCode=d.item COLLATE DATABASE_DEFAULT AND f.cstatus<>'INACTIVE')) BEGIN RAISERROR('Invalid legacy master mapping.',16,1); RETURN; END;
DECLARE @snap nvarchar(max),@prior nvarchar(max),@lock int,@err nvarchar(2048),@resource nvarchar(255),@ready bit,@drMatch bit,@same bit;
SET @snap=CONVERT(nvarchar(10),@si)+N'|'+CONVERT(nvarchar(max),(SELECT @wh warehouse,@sm salesman,(SELECT si,dr,cust,company,dt,created,po,addr,currency,exrate,total,grand,tax,discount,ds,ret,opening,wh,terms,pos FROM #h FOR XML RAW('header'),TYPE),(SELECT * FROM #d ORDER BY item,descr,qty,rate,amount FOR XML RAW('item'),TYPE) FOR XML RAW('snapshot'),TYPE));
SET @resource='EDI_LIVE_SAMPLE_DR_'+UPPER(@dr);
SET @drMatch=0; SET @ready=0; SET @same=0;
IF EXISTS(SELECT 1 FROM dbo.tEDISettings s CROSS JOIN #h h WHERE s.IntegrationName='SalesInvoice_QC_LIVE' AND s.Enabled=1 AND h.dt>=s.CutoverDate AND s.SourceWarehouse=h.wh COLLATE DATABASE_DEFAULT AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tDRHed d WHERE d.cDRNo=@dr AND d.cSONo=s.PilotOrder))) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
IF (SELECT COUNT(*) FROM dbo.tDRHed d CROSS JOIN #h h WHERE d.cDRNo=@dr AND d.cCustCode=h.cust COLLATE DATABASE_DEFAULT AND d.cSMCode=@sm AND d.cWhouse=@wh AND d.cstatus IN ('SUBMITTED','ACTIVE'))=1
AND NOT EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT GROUP BY d.cProdCode,d.cUnit HAVING SUM(d.nqty)=x.qty AND SUM(d.ntotalamt)=x.amount))
AND NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND NOT EXISTS(SELECT 1 FROM #d x WHERE x.item COLLATE DATABASE_DEFAULT=d.cProdCode AND x.uom COLLATE DATABASE_DEFAULT=d.cUnit)) SET @drMatch=1;
IF @Post=0 BEGIN
 SELECT 'PREVIEW' EDIAction,@SalesInvoice SourceInvoice,@si LegacySI,@dr LegacyDR,@wh LegacyWarehouse,@sm Salesman,grand InvoiceTotal,CONVERT(decimal(22,2),0) InitialHeaderAmount,@drMatch MatchingLiveDR,@ready PostingEnabled,(SELECT COUNT(*) FROM dbo.tSIHed WHERE cSINo=@si) ExistingLiveSI FROM #h;
 SELECT item,qty,rate,amount FROM #d; RETURN;
END;
IF @ready<>1 BEGIN RAISERROR('Live invoice posting is disabled or execution identity is exempt.',16,1); RETURN; END;
BEGIN TRY
 BEGIN TRANSACTION;
 EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('DR lock unavailable.',16,1);
 SET @resource='EDI_LIVE_SI_'+UPPER(@si);
 EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @lock<0 RAISERROR('SI lock unavailable.',16,1);
 IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings s WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #h h WHERE s.IntegrationName='SalesInvoice_QC_LIVE' AND s.Enabled=1 AND h.dt>=s.CutoverDate AND s.SourceWarehouse=h.wh COLLATE DATABASE_DEFAULT AND s.LegacyWarehouse=@wh AND (s.PilotOrder IS NULL OR EXISTS(SELECT 1 FROM dbo.tDRHed d WHERE d.cDRNo=@dr AND d.cSONo=s.PilotOrder))) RAISERROR('Live invoice posting disabled.',16,1);
 IF (SELECT COUNT(*) FROM dbo.tDRHed d WITH(UPDLOCK,HOLDLOCK) CROSS JOIN #h h WHERE d.cDRNo=@dr AND d.cCustCode=h.cust COLLATE DATABASE_DEFAULT AND d.cSMCode=@sm AND d.cWhouse=@wh AND d.cstatus IN ('SUBMITTED','ACTIVE'))<>1 OR @drMatch<>1 OR EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tDRDet d WITH(UPDLOCK,HOLDLOCK) WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT GROUP BY d.cProdCode,d.cUnit HAVING SUM(d.nqty)=x.qty AND SUM(d.ntotalamt)=x.amount)) OR EXISTS(SELECT 1 FROM dbo.tDRDet d WITH(UPDLOCK,HOLDLOCK) WHERE d.cDRNo=@dr AND NOT EXISTS(SELECT 1 FROM #d x WHERE x.item COLLATE DATABASE_DEFAULT=d.cProdCode AND x.uom COLLATE DATABASE_DEFAULT=d.cUnit)) RAISERROR('Matching live DR required.',16,1);
 SELECT @prior=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@SalesInvoice AND Status='Synced';
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo<>@SalesInvoice AND SyncedSnapshot IS NOT NULL AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) RAISERROR('Invoice number owned by another source.',16,1);
 IF (SELECT COUNT(*) FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND h.cDRNo=@dr AND h.cCustCode=x.cust COLLATE DATABASE_DEFAULT AND h.cSMCode=@sm AND h.cWHCode=@wh AND h.cSItype='CH' AND h.cstatus='ACTIVE' AND h.nSIAmt=x.grand AND h.dSIDate=x.dt AND h.nterms=x.terms)=1 AND (SELECT COUNT(*) FROM dbo.tSIDet WHERE cSINo=@si)=(SELECT COUNT(*) FROM #d) AND NOT EXISTS(SELECT 1 FROM #d x WHERE NOT EXISTS(SELECT 1 FROM dbo.tSIDet d WHERE d.cSINo=@si AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT AND d.nqty=x.qty AND d.nsrp=x.rate AND d.ntotal=x.amount)) SET @same=1;
 IF @prior IS NOT NULL BEGIN
 IF CONVERT(varbinary(max),@prior)<>CONVERT(varbinary(max),@snap) OR @same<>1 RAISERROR('Tracked live invoice differs; manual review required.',16,1);
 COMMIT; SELECT 'SKIP' EDIAction,@si LegacySI; RETURN; END;
 IF EXISTS(SELECT 1 FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@si OR (cDRNO=@dr AND cstatus<>'CANCELLED')) OR EXISTS(SELECT 1 FROM dbo.tSIDet WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='SI' AND cDocNo=@si) OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2 WHERE cDocType='SI' AND cDocNo=@si) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSINo=@si) RAISERROR('Live number/DR collision or orphan application.',16,1);
 INSERT dbo.tSIHed(cSINO,dSIDate,cSItype,cCustRefPO,cWHCode,cCustCode,cAddress,cSMcode,nterms,cDRNO,nDiscnt,cCurrency,nrate,nprcntevat,nSItrueamt,nSIAmt,isFOB,nFob,nEVAT,nPaidAmt,npdcamt,cstatus,dentry,cuserid,dmodidate,cmodiby,printed)
 SELECT si,dt,'CH',po,@wh,cust,LEFT(addr,100),@sm,terms,dr,0,'P',exrate,0,0,0,0,0,0,0,0,'ACTIVE',created,'EDI',modified,'EDI','NO' FROM #h;
 SELECT IDENTITY(int,1,1) AS rownum,* INTO #lines FROM #d;
 DECLARE @i int,@last int; SELECT @i=MIN(rownum),@last=MAX(rownum) FROM #lines;
 WHILE @i<=@last BEGIN
 INSERT dbo.tSIDet(cSINo,cprodcode,cproddesc,cunit,nqty,nsrp,ndiscnt,ncost,ntotal,nsrpadj,nconversion,nStdPrice,nLowestPrice,nqtyinpacks,nAmount,nPrice)
 SELECT @si,item,descr,uom,qty,rate,0,0,amount,0,conv,0,0,0,0,0 FROM #lines WHERE rownum=@i;
 SET @i=@i+1; END;
 IF (SELECT COUNT(*) FROM dbo.tSIDet WHERE cSINo=@si)<>(SELECT COUNT(*) FROM #d) OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed h CROSS JOIN #h x WHERE h.cSINo=@si AND h.nSIAmt=x.grand AND h.nPaidAmt=0 AND h.nPDCamt=0 AND h.nEVAT=0 AND h.cstatus='ACTIVE') RAISERROR('Native invoice result mismatch.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@SalesInvoice) UPDATE dbo.tEDITransaction SET SyncedSnapshot=@snap,LastAction='INSERT',Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='SalesInvoice_QC_LIVE' AND DocumentNo=@SalesInvoice;
 ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('SalesInvoice_QC_LIVE',@SalesInvoice,@snap,'INSERT','Synced',GETDATE(),GETDATE(),0);
 INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('SalesInvoice_QC_LIVE',@SalesInvoice,'INSERT','Synced',GETDATE(),'Native trigger-backed invoice posting');
 COMMIT; SELECT 'INSERT' EDIAction,@si LegacySI;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END
