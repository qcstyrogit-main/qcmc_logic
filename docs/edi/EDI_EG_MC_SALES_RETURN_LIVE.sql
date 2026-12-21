ALTER PROCEDURE dbo.sp_EDI_EG_SalesReturn_Live
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */

 @CreditNote varchar(140), @Post bit=0, @ConfirmedGrade char(1)=NULL
AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF DB_NAME()<>'ARISMC' OR @CreditNote IS NULL OR @CreditNote NOT LIKE 'ACC-SINV-%' OR @CreditNote LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid MC return pilot identity',16,1); RETURN; END;
CREATE TABLE #src(cn varchar(140),company nvarchar(140),cust varchar(140),cnstatus int,cnstock int,cnreturn int,cnamount decimal(28,9),cnoutstanding decimal(28,9),cnDate datetime,rdn varchar(140),rdnstatus int,rdnreturn int,rdncompany nvarchar(140),rdncust varchar(140),rdndate datetime,originalDN varchar(140),originalDR varchar(140),originalStatus int,originalCompany nvarchar(140),originalCust varchar(140),line varchar(140),returnline varchar(140),originalLine varchar(140),item varchar(140),descr nvarchar(500),uom varchar(140),qty decimal(28,9),stockqty decimal(28,9),rate decimal(28,12),amount decimal(28,9),rqty decimal(28,9),oqty decimal(28,9),wh nvarchar(140),whreject int,sleqty decimal(28,9),slecount int,originalSI varchar(140),originalSIcount int,originalSIno varchar(140),originalSIbalance decimal(28,9),cnitemcount int,rdnitemcount int,originalwh varchar(140),factor decimal(28,9));
DECLARE @so varchar(10), @r nvarchar(max),@q nvarchar(max),@co nvarchar(140),@cust char(5),@dr char(10),@sm char(2),@wh char(5),@rdn varchar(140),@si char(10),@amt decimal(22,2),@dt datetime,@sr varchar(10),@lock int,@err nvarchar(2048);
SET @r=N'SELECT c.name,c.company,cu.custom_legacy_mc_code,c.docstatus,c.update_stock,c.is_return,c.grand_total,c.outstanding_amount,c.posting_date,r.name,r.docstatus,r.is_return,r.company,r.customer,r.posting_date,o.name,o.custom_dr_number,o.docstatus,o.company,o.customer,i.name,ri.name,oi.name,i.item_code,i.item_name,i.stock_uom,i.qty,i.stock_qty,i.rate,i.amount,ri.stock_qty,oi.stock_qty,ri.warehouse,w.is_rejected_warehouse,(SELECT CAST(COALESCE(SUM(s.actual_qty),0) AS DECIMAL(28,9)) FROM ^_8d91d7e272ff3204^.^tabStock Ledger Entry^ s WHERE s.voucher_type=''Delivery Note'' AND s.voucher_no=r.name AND s.voucher_detail_no=ri.name AND s.item_code=ri.item_code AND s.warehouse=ri.warehouse AND s.is_cancelled=0),(SELECT COUNT(*) FROM ^_8d91d7e272ff3204^.^tabStock Ledger Entry^ s WHERE s.voucher_type=''Delivery Note'' AND s.voucher_no=r.name AND s.voucher_detail_no=ri.name AND s.is_cancelled=0),os.name,(SELECT COUNT(DISTINCT z.parent) FROM ^_8d91d7e272ff3204^.^tabSales Invoice Item^ z JOIN ^_8d91d7e272ff3204^.^tabSales Invoice^ zz ON zz.name=z.parent WHERE z.delivery_note=o.name AND z.dn_detail=oi.name AND zz.docstatus=1 AND zz.is_return=0),os.custom_invoice_number,os.outstanding_amount,(SELECT COUNT(*) FROM ^_8d91d7e272ff3204^.^tabSales Invoice Item^ z WHERE z.parent=c.name),(SELECT COUNT(*) FROM ^_8d91d7e272ff3204^.^tabDelivery Note Item^ z WHERE z.parent=r.name),o.set_warehouse,i.conversion_factor FROM ^_8d91d7e272ff3204^.^tabSales Invoice^ c JOIN ^_8d91d7e272ff3204^.^tabCustomer^ cu ON cu.name=c.customer JOIN ^_8d91d7e272ff3204^.^tabSales Invoice Item^ i ON i.parent=c.name JOIN ^_8d91d7e272ff3204^.^tabDelivery Note^ r ON r.name=i.delivery_note JOIN ^_8d91d7e272ff3204^.^tabDelivery Note Item^ ri ON ri.parent=r.name AND ri.name=i.dn_detail AND ri.item_code=i.item_code JOIN ^_8d91d7e272ff3204^.^tabDelivery Note^ o ON o.name=r.return_against JOIN ^_8d91d7e272ff3204^.^tabDelivery Note Item^ oi ON oi.parent=o.name AND oi.name=ri.dn_detail AND oi.item_code=ri.item_code JOIN ^_8d91d7e272ff3204^.^tabWarehouse^ w ON w.name=ri.warehouse AND w.company=c.company JOIN ^_8d91d7e272ff3204^.^tabSales Invoice Item^ osi ON osi.delivery_note=o.name AND osi.dn_detail=oi.name JOIN ^_8d91d7e272ff3204^.^tabSales Invoice^ os ON os.name=osi.parent AND os.docstatus=1 AND os.is_return=0 AND os.company=c.company AND os.customer=c.customer WHERE c.name='''+@CreditNote+''' AND r.customer=c.customer AND o.customer=c.customer';
SET @r=REPLACE(@r,N'^',NCHAR(96));
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+''')'; INSERT #src EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #src x WHERE x.factor IS NULL OR x.factor<=0 OR x.qty IS NULL OR x.stockqty IS NULL OR x.rate IS NULL OR x.amount IS NULL OR ABS(x.qty*x.factor-x.stockqty)>0.000001 OR NULLIF(RTRIM(x.uom),'') IS NULL OR (SELECT COUNT(*) FROM dbo.tfgmastfile m WHERE m.cProdCode=x.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' AND NULLIF(RTRIM(m.cunit),'') IS NOT NULL)<>1) BEGIN RAISERROR('Invalid return stock conversion or master unit.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #src x JOIN dbo.tfgmastfile m ON m.cProdCode=x.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE' WHERE UPPER(RTRIM(x.uom)) COLLATE DATABASE_DEFAULT<>UPPER(RTRIM(m.cunit)) AND NOT (UPPER(RTRIM(x.uom)) IN ('PC','PCS') AND UPPER(RTRIM(m.cunit)) IN ('PC','PCS')) AND NOT (UPPER(RTRIM(x.uom)) IN ('PCK','PKS') AND UPPER(RTRIM(m.cunit)) IN ('PCK','PKS')) AND NOT (UPPER(RTRIM(x.uom)) IN ('KG','KGS') AND UPPER(RTRIM(m.cunit)) IN ('KG','KGS'))) BEGIN RAISERROR('Return stock unit compatibility review required.',16,1); RETURN; END;
UPDATE x SET qty=x.stockqty,rate=x.rate/NULLIF(x.factor,0),uom=RTRIM(m.cunit) FROM #src x JOIN dbo.tfgmastfile m ON m.cProdCode=x.item COLLATE DATABASE_DEFAULT AND m.cstatus<>'INACTIVE';
IF NOT EXISTS(SELECT 1 FROM #src) BEGIN RAISERROR('Missing linked physical return source',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #src WHERE company<>N'Multiplast Corporation' OR rdncompany<>company OR originalCompany<>company OR cnstatus<>1 OR cnstock<>0 OR cnreturn<>1 OR rdnstatus<>1 OR rdnreturn<>1 OR originalStatus<>1 OR qty>=0 OR stockqty<>qty OR rqty<>stockqty OR oqty<ABS(rqty) OR sleqty<>-rqty OR slecount<>1 OR originalSIcount<>1 OR originalSIbalance<>0 OR cnamount>=0 OR cnoutstanding IS NULL OR cnoutstanding<cnamount OR cnoutstanding>0 OR cnoutstanding<>ROUND(cnoutstanding,2) OR rate<0 OR amount<>ROUND(qty*rate,2) OR LEN(cust) NOT BETWEEN 1 AND 5 OR LEN(originalDR) NOT BETWEEN 1 AND 10 OR LEN(originalSIno) NOT BETWEEN 1 AND 10 OR LEN(item)>10 OR LEN(descr)>60 OR LEN(uom)>6 OR qty<>ROUND(qty,2) OR rate<>ROUND(rate,4)) OR (SELECT COUNT(*) FROM #src)<>(SELECT MAX(cnitemcount) FROM #src) OR (SELECT COUNT(*) FROM #src)<>(SELECT MAX(rdnitemcount) FROM #src) OR (SELECT COUNT(DISTINCT returnline) FROM #src)<>(SELECT COUNT(*) FROM #src) OR (SELECT COUNT(DISTINCT item) FROM #src)<>(SELECT COUNT(*) FROM #src) OR (SELECT COUNT(DISTINCT rdn) FROM #src)<>1 OR (SELECT COUNT(DISTINCT originalSI) FROM #src)<>1 OR (SELECT COUNT(DISTINCT wh) FROM #src)<>1 OR (SELECT SUM(amount) FROM #src)<>(SELECT MAX(cnamount) FROM #src) BEGIN RAISERROR('Unsupported or inconsistent return source',16,1); RETURN; END;
SELECT TOP 1 @co=company,@cust=cust,@dr=originalDR,@rdn=rdn,@si=originalSIno,@amt=-cnamount,@dt=cnDate FROM #src;

DECLARE @sourcewh varchar(140),@originalwh varchar(10),@sourceSI varchar(140),@originalDN varchar(140),@grade char(1),@ready bit,@tracked bit,@resource nvarchar(255);
SELECT TOP 1 @sourcewh=originalwh,@sourceSI=originalSI,@originalDN=originalDN FROM #src;
EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@sourcewh,@LegacyWarehouse=@originalwh OUTPUT;
-- Return destination, not original dispatch warehouse, determines grade.
DECLARE @returnSourceWh varchar(140); SELECT TOP 1 @returnSourceWh=wh FROM #src;
SET @wh=NULL; SET @grade=NULL;
IF LEFT(@returnSourceWh,5)='HO - ' BEGIN
 SET @wh=CASE @returnSourceWh WHEN 'HO - MC1' THEN 'MCWH3' WHEN 'HO - MC2' THEN 'MCWH3' WHEN 'HO - Laguna - MC' THEN 'CALBS' WHEN 'HO - CDO - MC' THEN 'CDOBS' WHEN 'HO - Davao - MC' THEN 'DAVBS' WHEN 'HO - Iloilo - MC' THEN 'ILOBS' WHEN 'HO - La Union - MC' THEN 'LAUBS' WHEN 'HO - Pampanga - MC' THEN 'PAMBS' WHEN 'HO - Bacolod - MC' THEN 'BACBS' WHEN 'HO - Quezon - MC' THEN 'QUEBS' WHEN 'HO - Cebu - MC' THEN 'CEBBS' WHEN 'HO - Zamboanga - MC' THEN 'ZAMBS' END;
 IF @wh IS NOT NULL SET @grade='N';
END ELSE IF LEFT(@returnSourceWh,5)='FG - ' AND NOT EXISTS(SELECT 1 FROM #src WHERE ISNULL(whreject,0)<>0) BEGIN
 EXEC dbo.sp_EDI_EG_ResolveFGWarehouse @SourceWarehouse=@returnSourceWh,@LegacyWarehouse=@wh OUTPUT;
 IF @returnSourceWh='FG - MC2' SET @wh='MCWH2'; IF @returnSourceWh='FG - J&T' SET @wh='MCWH4';
 IF @wh IS NOT NULL SET @grade='Y';
END;
IF NOT EXISTS(SELECT 1 FROM dbo.mWhouse WHERE cWhouse=@wh AND cStatus='ACTIVE') BEGIN SET @wh=NULL; SET @grade=NULL; END;
IF @ConfirmedGrade IS NOT NULL AND @grade IS NOT NULL AND @ConfirmedGrade<>@grade BEGIN RAISERROR('Confirmed grade conflicts with return warehouse.',16,1); RETURN; END;
SET @ready=0; SET @tracked=0;
IF @Post IS NULL OR @@TRANCOUNT<>0 OR @originalwh IS NULL BEGIN RAISERROR('Unsupported original warehouse or posting request.',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_MC_LIVE' AND DocumentNo=@sourceSI AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si)
AND EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='DeliveryNote_MC_LIVE' AND DocumentNo=@originalDN AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@dr)
AND (SELECT COUNT(*) FROM dbo.tDRHed h JOIN dbo.tSIHed x ON x.cDRNo=h.cDRNo AND x.cSINo=@si AND x.cCustCode=h.cCustCode AND x.cstatus='ACTIVE' WHERE h.cDRNo=@dr AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cWhouse=@originalwh)=1 SET @tracked=1;
SELECT @sm=h.cSMcode,@so=h.cSONo FROM dbo.tDRHed h WHERE h.cDRNo=@dr AND h.cCustCode=@cust;
IF EXISTS(SELECT 1 FROM dbo.tEDISettings WHERE IntegrationName='SalesReturn_MC_LIVE' AND Enabled=1 AND SourceWarehouse=(SELECT TOP 1 wh FROM #src) COLLATE DATABASE_DEFAULT AND LegacyWarehouse=@wh AND CutoverDate<=@dt AND (PilotOrder IS NULL OR PilotOrder=@so)) AND LOWER(SYSTEM_USER) NOT IN ('qcedsa0'+CHAR(92)+'eryk','qcedsa0'+CHAR(92)+'francisd','qcedsa0'+CHAR(92)+'aljor','qcedsa0'+CHAR(92)+'kevin','qcedsa0'+CHAR(92)+'migs') SET @ready=1;
DECLARE @db nvarchar(100),@ar nvarchar(140); SET @db=NCHAR(96)+N'_8d91d7e272ff3204'+NCHAR(96)+N'.'+NCHAR(96);
 DECLARE @cmParty varchar(140),@cmRemaining decimal(22,2);
 SELECT TOP 1 @cmRemaining=-cnoutstanding FROM #src;
 SET @r=N'SELECT customer,debit_to FROM '+@db+N'tabSales Invoice'+NCHAR(96)+N' WHERE name='''+@CreditNote+'''';
 CREATE TABLE #cmParty(party varchar(140),ar nvarchar(140)); SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #cmParty EXEC sp_executesql @q;
 IF (SELECT COUNT(*) FROM #cmParty)<>1 BEGIN RAISERROR('Credit customer missing.',16,1); RETURN; END;
 SELECT @cmParty=party,@ar=ar FROM #cmParty;
CREATE TABLE #p(typ varchar(140),doc varchar(140),party varchar(140),ptype varchar(140),acct nvarchar(140),amount decimal(28,9),target_company nvarchar(140),target_customer varchar(140),target_ds int,target_return int,target_si varchar(140),target_date datetime,target_gross decimal(28,9),target_outstanding decimal(28,9),target_acct nvarchar(140),target_currency varchar(10),ledger_id varchar(140),ledger_posting datetime,ledger_created datetime);
SET @r=N'SELECT p.against_voucher_type,p.against_voucher_no,p.party,p.party_type,p.account,p.amount,s.company,s.customer,s.docstatus,s.is_return,s.custom_invoice_number,s.posting_date,s.grand_total,s.outstanding_amount,s.debit_to,s.currency,p.name,p.posting_date,p.creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' p LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=p.against_voucher_no AND p.against_voucher_type=''Sales Invoice'' WHERE p.voucher_type=''Sales Invoice'' AND p.voucher_no='''+@CreditNote+''' AND p.delinked=0';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #p EXEC sp_executesql @q;
-- ERPNext reconciliation creates a balanced Credit Note Journal Entry, not a replacement source PLE.
CREATE TABLE #recon(jv varchar(140),company nvarchar(140),ds int,vt varchar(140),typ varchar(140),doc varchar(140),party varchar(140),ptype varchar(140),acct nvarchar(140),amount decimal(28,9),target_company nvarchar(140),target_customer varchar(140),target_ds int,target_return int,target_si varchar(140),target_date datetime,target_gross decimal(28,9),target_outstanding decimal(28,9),target_acct nvarchar(140),target_currency varchar(10),ledger_id varchar(140),ledger_posting datetime,ledger_created datetime);
SET @r=N'SELECT p.voucher_no,j.company,j.docstatus,j.voucher_type,p.against_voucher_type,p.against_voucher_no,p.party,p.party_type,p.account,p.amount,s.company,s.customer,s.docstatus,s.is_return,s.custom_invoice_number,s.posting_date,s.grand_total,s.outstanding_amount,s.debit_to,s.currency,p.name,p.posting_date,p.creation FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' p JOIN '+@db+N'tabJournal Entry'+NCHAR(96)+N' j ON j.name=p.voucher_no LEFT JOIN '+@db+N'tabSales Invoice'+NCHAR(96)+N' s ON s.name=p.against_voucher_no AND p.against_voucher_type=''Sales Invoice'' WHERE p.voucher_type=''Journal Entry'' AND p.delinked=0 AND EXISTS(SELECT 1 FROM '+@db+N'tabPayment Ledger Entry'+NCHAR(96)+N' x WHERE x.voucher_type=''Journal Entry'' AND x.voucher_no=p.voucher_no AND x.against_voucher_type=''Sales Invoice'' AND x.against_voucher_no='''+@CreditNote+''' AND x.delinked=0)';
SET @q=N'SELECT * FROM OPENQUERY(QCMC, '''+REPLACE(@r,'''','''''')+N''')'; INSERT #recon EXEC sp_executesql @q;
IF EXISTS(SELECT 1 FROM #recon WHERE ds<>1 OR vt<>'Credit Note' OR company<>N'Multiplast Corporation' OR ISNULL(typ,'')<>'Sales Invoice' OR ISNULL(party,'')<>@cmParty OR ISNULL(ptype,'')<>'Customer' OR ISNULL(acct,'')<>@ar OR amount IS NULL OR amount=0 OR amount<>ROUND(amount,2) OR (doc=@CreditNote AND amount<=0) OR (doc<>@CreditNote AND (amount>=0 OR ISNULL(target_return,1)<>0))) OR EXISTS(SELECT jv FROM #recon GROUP BY jv HAVING SUM(amount)<>0 OR COUNT(DISTINCT CASE WHEN amount>0 THEN doc END)<>1 OR SUM(CASE WHEN doc=@CreditNote THEN amount ELSE 0 END)<=0) BEGIN RAISERROR('Unbalanced or ambiguous reconciliation Journal Entry.',16,1); RETURN; END;
-- Preserve original negative credit ledger; apply the positive self offset and negative target allocations.
INSERT #p(typ,doc,party,ptype,acct,amount,target_company,target_customer,target_ds,target_return,target_si,target_date,target_gross,target_outstanding,target_acct,target_currency,ledger_id,ledger_posting,ledger_created)
SELECT typ,doc,party,ptype,acct,amount,target_company,target_customer,target_ds,target_return,target_si,target_date,target_gross,target_outstanding,target_acct,target_currency,ledger_id,ledger_posting,ledger_created FROM #recon;

IF NOT EXISTS(SELECT 1 FROM #p) OR EXISTS(SELECT 1 FROM #p WHERE typ<>'Sales Invoice' OR party<>@cmParty OR ptype<>'Customer' OR acct<>@ar OR amount IS NULL OR amount=0 OR (doc<>@CreditNote AND amount>=0) OR amount<>ROUND(amount,2) OR target_company IS NULL OR target_company<>N'Multiplast Corporation' OR target_customer<>@cmParty OR target_ds<>1 OR target_acct<>@ar OR target_currency<>'PHP' OR (doc<>@CreditNote AND (target_return<>0 OR ISNULL(LEN(target_si),0) NOT BETWEEN 1 AND 10 OR target_gross<=0 OR target_outstanding<0 OR target_outstanding>target_gross))) OR (SELECT SUM(amount) FROM #p)<>-@amt OR ISNULL((SELECT SUM(amount) FROM #p WHERE doc=@CreditNote),0)<>-@cmRemaining BEGIN RAISERROR('Unsupported or inconsistent active PLE application evidence.',16,1); RETURN; END;
IF EXISTS(SELECT doc FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_gross HAVING -SUM(amount)>target_gross) BEGIN RAISERROR('Credit exceeds target invoice.',16,1); RETURN; END;

SELECT doc TargetInvoice,target_si LegacySI,target_date InvoiceDate,target_gross InvoiceGross,target_outstanding CurrentERPOutstanding,-SUM(amount) DesiredAppliedAmount,MIN(ledger_created) FirstPLECreated,MAX(ledger_created) LastPLECreated,MIN(ledger_posting) FirstPLEPostingDate,MAX(ledger_posting) LastPLEPostingDate,COUNT(*) SourceLedgerRows
INTO #applications FROM #p WHERE doc<>@CreditNote GROUP BY doc,target_si,target_date,target_gross,target_outstanding;


 IF EXISTS(SELECT LegacySI FROM #applications GROUP BY LegacySI HAVING COUNT(*)>1) BEGIN RAISERROR('Ambiguous application target.',16,1); RETURN; END;


IF @Post=0 BEGIN SELECT CASE WHEN @wh IS NULL THEN 'WAREHOUSE_REVIEW' WHEN @grade IS NULL OR @grade NOT IN ('Y','N') THEN 'GRADE_REVIEW' ELSE 'PREVIEW' END EDIAction,@CreditNote SourceCredit,@rdn ReturnDN,@dr OriginalDR,@si OriginalSI,@amt CreditAmount,@wh ReturnWarehouse,@grade Grade,@tracked TrackedOriginal,@ready PostingEnabled; SELECT item,-qty ReturnQty,rate,-amount ReturnValue,wh,sleqty FROM #src; SELECT * FROM #applications; RETURN; END;
IF @wh IS NULL OR @grade IS NULL OR @grade NOT IN ('Y','N') OR @tracked<>1 OR @ready<>1 BEGIN RAISERROR('Live return posting disabled, untracked originals or unconfirmed route/grade.',16,1); RETURN; END;
BEGIN TRY
BEGIN TRANSACTION;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('EDI lock unavailable.',16,1);
SET @resource='EDI_LIVE_SAMPLE_DR_'+UPPER(@dr);
EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('DR lock unavailable.',16,1);
SET @resource='EDI_LIVE_SI_'+UPPER(@si);
EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('SI lock unavailable.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesReturn_MC_LIVE' AND Enabled=1 AND SourceWarehouse=(SELECT TOP 1 wh FROM #src) COLLATE DATABASE_DEFAULT AND LegacyWarehouse=@wh AND CutoverDate<=@dt AND (PilotOrder IS NULL OR PilotOrder=@so)) RAISERROR('Return posting disabled.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesInvoice_MC_LIVE' AND DocumentNo=@sourceSI AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) OR NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='DeliveryNote_MC_LIVE' AND DocumentNo=@originalDN AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@dr) OR (SELECT COUNT(*) FROM dbo.tDRHed h WITH(UPDLOCK,HOLDLOCK) JOIN dbo.tSIHed x WITH(UPDLOCK,HOLDLOCK) ON x.cDRNo=h.cDRNo AND x.cSINo=@si AND x.cCustCode=h.cCustCode AND x.cstatus='ACTIVE' WHERE h.cDRNo=@dr AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cWhouse=@originalwh)<>1 RAISERROR('Tracked original DR/SI mismatch.',16,1);
IF EXISTS(SELECT 1 FROM #src x WHERE (SELECT COUNT(*) FROM dbo.tDRDet d WHERE d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT AND d.nqty>=-x.qty)<>1) RAISERROR('Ambiguous or invalid original DR items.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=@co AND SourceDocType='LIVE:Sales Invoice' AND SourceDetailKey=@rdn AND LegacyDocType='SR' AND SourceDocumentNo<>@CreditNote) OR EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE SourceCompany=@co AND SourceDocType='LIVE:Sales Invoice' AND SourceDocumentNo=@CreditNote AND (LegacyDocType<>'SR' OR SourceDetailKey<>@rdn)) RAISERROR('Return DN or CN already mapped differently.',16,1);
CREATE TABLE #num(LegacyDocumentNo varchar(10),EDIAction varchar(20));
INSERT #num EXEC dbo.sp_EDI_EG_ReserveReceivableNumber @SourceCompany=@co,@SourceDocType='LIVE:Sales Invoice',@SourceDocumentNo=@CreditNote,@SourceDetailKey=@rdn,@LegacyDocType='SR',@Reserve=1;
SELECT @sr=LegacyDocumentNo FROM #num;
IF @sr IS NULL OR EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@sr AND (SourceCompany<>@co OR SourceDocType<>'LIVE:Sales Invoice' OR SourceDocumentNo<>@CreditNote OR SourceDetailKey<>@rdn OR LegacyDocType<>'SR')) RAISERROR('Return number ownership mismatch.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE cSRNo=@sr)
BEGIN
IF NOT EXISTS(SELECT 1 FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesReturn_MC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced' AND LastAction IN ('INSERT','UPDATE') AND SyncedSnapshot=@sr+'|'+@dr+'|'+@si) OR (SELECT COUNT(*) FROM dbo.tSaleRetHed WITH(UPDLOCK,HOLDLOCK) WHERE cSRNo=@sr AND DRNo=@dr AND cCustCode=@cust AND cSMCode=@sm AND cWhouse=@wh AND nPDCamt=0 AND cstatus='ACTIVE' AND dSRDate=@dt AND cuserid='EDI')<>1 OR EXISTS(SELECT 1 FROM dbo.tORDet2 WHERE cDocType='SR' AND cDocNo=@sr) RAISERROR('Return identity or applications require review.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tSaleRetDet WITH(UPDLOCK,HOLDLOCK) WHERE cSRNo=@sr AND (cGood<>@grade OR cLoccode<>'OLD' OR cLotnumber<>'OLD')) RAISERROR('Changed grade/location/lot requires amendment review.',16,1);
DECLARE @oldDetail nvarchar(max),@newDetail nvarchar(max),@priorDetail nvarchar(max),@dItem varchar(10),@dDesc varchar(60),@dUom varchar(6),@dQty decimal(22,2),@dRate decimal(22,4),@dAction varchar(10);
SELECT @oldDetail=CONVERT(nvarchar(max),(SELECT RTRIM(cProdcode) item,cGood grade,RTRIM(cLoccode) loc,RTRIM(cLotnumber) lot,RTRIM(cProdDesc) descr,RTRIM(cUnit) uom,nQty qty,nprice rate,ntotal amount FROM dbo.tSaleRetDet WHERE cSRNo=@sr ORDER BY cProdcode,cGood,cLoccode,cLotnumber FOR XML RAW('line'),ROOT('details'),TYPE));
SELECT @priorDetail=SyncedSnapshot FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='ReturnDetails_MC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced';
IF @priorDetail IS NULL OR @priorDetail<>@oldDetail RAISERROR('Prior return snapshot missing or legacy drift.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSRNo=@sr) OR EXISTS(SELECT 1 FROM #applications)
BEGIN
IF (SELECT COUNT(*) FROM dbo.tSaleRetDet WHERE cSRNo=@sr)<>(SELECT COUNT(*) FROM #src) OR EXISTS(SELECT 1 FROM #src x WHERE NOT EXISTS(SELECT 1 FROM dbo.tSaleRetDet d WHERE d.cSRNo=@sr AND d.cProdcode=x.item COLLATE DATABASE_DEFAULT AND d.cGood=@grade AND d.cLoccode='OLD' AND d.cLotnumber='OLD' AND d.nQty=-x.qty AND d.nprice=x.rate AND d.ntotal=-x.amount AND d.cUnit=x.uom COLLATE DATABASE_DEFAULT AND RTRIM(d.cProdDesc)=RTRIM(x.descr) COLLATE DATABASE_DEFAULT)) OR NOT EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE cSRNo=@sr AND nsramt=@amt) RAISERROR('Applied return detail change requires unapplication first.',16,1);
COMMIT; DECLARE @syncResult int; EXEC @syncResult=dbo.sp_EDI_EG_SyncCreditApplications_Live @CreditNote=@CreditNote,@Post=1; RETURN @syncResult;
END;
IF NOT EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE cSRNo=@sr AND nPaidAmt=0) RAISERROR('Unexplained return paid amount.',16,1);
IF EXISTS(SELECT 1 FROM #src x JOIN dbo.tSaleRetDet d ON d.cSRNo=@sr AND d.cProdcode=x.item COLLATE DATABASE_DEFAULT WHERE d.cUnit<>x.uom COLLATE DATABASE_DEFAULT) RAISERROR('Changed return unit requires amendment review.',16,1);
IF EXISTS(SELECT 1 FROM #src x JOIN dbo.tDRDet d ON d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT WHERE d.nqty<-x.qty+ISNULL((SELECT SUM(z.nQty) FROM dbo.tSaleRetDet z JOIN dbo.tSaleRetHed h ON h.cSRNo=z.cSRNo WHERE h.DRNo=@dr AND h.cstatus='ACTIVE' AND h.cSRNo<>@sr AND z.cProdcode=d.cProdCode),0)) RAISERROR('Cumulative return exceeds original DR.',16,1);
DECLARE delta CURSOR LOCAL FAST_FORWARD FOR SELECT COALESCE(x.item COLLATE DATABASE_DEFAULT,d.cProdcode),x.descr,x.uom,-x.qty,x.rate,CASE WHEN x.item IS NULL THEN 'DELETE' WHEN d.cProdcode IS NULL THEN 'INSERT' ELSE 'UPDATE' END FROM #src x FULL OUTER JOIN (SELECT cProdcode,cProdDesc,cUnit,nQty,nprice FROM dbo.tSaleRetDet WHERE cSRNo=@sr AND cGood=@grade AND cLoccode='OLD' AND cLotnumber='OLD') d ON d.cProdcode=x.item COLLATE DATABASE_DEFAULT WHERE x.item IS NULL OR d.cProdcode IS NULL OR d.nQty<>-x.qty OR d.nprice<>x.rate OR RTRIM(d.cProdDesc)<>RTRIM(x.descr) COLLATE DATABASE_DEFAULT ORDER BY CASE WHEN x.item IS NULL THEN 0 WHEN -x.qty<d.nQty THEN 1 ELSE 2 END,COALESCE(x.item COLLATE DATABASE_DEFAULT,d.cProdcode);
OPEN delta; FETCH NEXT FROM delta INTO @dItem,@dDesc,@dUom,@dQty,@dRate,@dAction;
WHILE @@FETCH_STATUS=0 BEGIN
IF @dAction='DELETE' DELETE dbo.tSaleRetDet WHERE cSRNo=@sr AND cProdcode=@dItem AND cGood=@grade AND cLoccode='OLD' AND cLotnumber='OLD';
ELSE IF @dAction='UPDATE' UPDATE dbo.tSaleRetDet SET cProdDesc=@dDesc,nQty=@dQty,nprice=@dRate WHERE cSRNo=@sr AND cProdcode=@dItem AND cGood=@grade AND cLoccode='OLD' AND cLotnumber='OLD';
ELSE INSERT dbo.tSaleRetDet(cSRNo,cProdcode,cGood,cProdDesc,cUnit,nQty,nprice,cRemarks,cLoccode,cLotnumber) VALUES(@sr,@dItem,@grade,@dDesc,@dUom,@dQty,@dRate,'','OLD','OLD');
IF @@ROWCOUNT<>1 RAISERROR('Return detail delta row mismatch.',16,1);
FETCH NEXT FROM delta INTO @dItem,@dDesc,@dUom,@dQty,@dRate,@dAction;
END;
CLOSE delta; DEALLOCATE delta;
IF NOT EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE cSRNo=@sr AND nsramt=@amt AND nPaidAmt=0 AND nPDCamt=0) OR (SELECT COUNT(*) FROM dbo.tSaleRetDet WHERE cSRNo=@sr)<>(SELECT COUNT(*) FROM #src) OR EXISTS(SELECT 1 FROM #src x WHERE NOT EXISTS(SELECT 1 FROM dbo.tSaleRetDet d WHERE d.cSRNo=@sr AND d.cProdcode=x.item COLLATE DATABASE_DEFAULT AND d.cGood=@grade AND d.cLoccode='OLD' AND d.cLotnumber='OLD' AND d.nQty=-x.qty AND d.nprice=x.rate AND d.ntotal=-x.amount)) RAISERROR('Native return delta mismatch.',16,1);
SELECT @newDetail=CONVERT(nvarchar(max),(SELECT RTRIM(cProdcode) item,cGood grade,RTRIM(cLoccode) loc,RTRIM(cLotnumber) lot,RTRIM(cProdDesc) descr,RTRIM(cUnit) uom,nQty qty,nprice rate,ntotal amount FROM dbo.tSaleRetDet WHERE cSRNo=@sr ORDER BY cProdcode,cGood,cLoccode,cLotnumber FOR XML RAW('line'),ROOT('details'),TYPE));
IF @newDetail<>@oldDetail BEGIN
UPDATE dbo.tEDITransaction SET SyncedSnapshot=@newDetail,LastAction='UPDATE',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName='ReturnDetails_MC_LIVE' AND DocumentNo=@CreditNote;
UPDATE dbo.tEDITransaction SET LastAction='UPDATE',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE() WHERE IntegrationName='SalesReturn_MC_LIVE' AND DocumentNo=@CreditNote;
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('SalesReturn_MC_LIVE',@CreditNote,'UPDATE','Synced',GETDATE(),'Native return detail delta');
END;
COMMIT; SELECT CASE WHEN @newDetail=@oldDetail THEN 'SKIP' ELSE 'UPDATE' END EDIAction,@sr LegacySR; RETURN 10;
END;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesReturn_MC_LIVE' AND DocumentNo=@CreditNote AND Status='Synced') OR EXISTS(SELECT 1 FROM dbo.tSaleRetHed_EDI WHERE cSRNo=@sr) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet WHERE cSRNo=@sr) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2 WHERE cSRNo=@sr) RAISERROR('Missing tracked return or collision.',16,1);
IF EXISTS(SELECT 1 FROM #src x JOIN dbo.tDRDet d ON d.cDRNo=@dr AND d.cProdCode=x.item COLLATE DATABASE_DEFAULT WHERE d.nqty<-x.qty+ISNULL((SELECT SUM(z.nQty) FROM dbo.tSaleRetDet z JOIN dbo.tSaleRetHed h ON h.cSRNo=z.cSRNo WHERE h.DRNo=@dr AND h.cstatus='ACTIVE' AND z.cProdcode=d.cProdCode),0)) RAISERROR('Cumulative return exceeds original DR.',16,1);
INSERT dbo.tSaleRetHed(cSRNo,dSRDate,cCustcode,cSMCode,cWhouse,cSRAF,nsramt,nPaidAmt,nPDCamt,cstatus,dentry,cuserid,isFOB,cREMARKS,DRNo) VALUES(@sr,@dt,@cust,@sm,@wh,@dr,0,0,0,'ACTIVE',GETDATE(),'EDI',0,@CreditNote,@dr);
DECLARE @item varchar(10),@descr varchar(60),@uom varchar(6),@qty decimal(22,2),@rate decimal(22,4),@amount decimal(22,2);
DECLARE lines CURSOR LOCAL FAST_FORWARD FOR SELECT item,descr,uom,-qty,rate,-amount FROM #src ORDER BY item;
OPEN lines; FETCH NEXT FROM lines INTO @item,@descr,@uom,@qty,@rate,@amount;
WHILE @@FETCH_STATUS=0 BEGIN
 INSERT dbo.tSaleRetDet(cSRNo,cProdcode,cGood,cProdDesc,cUnit,nQty,nprice,cRemarks,cLoccode,cLotnumber) VALUES(@sr,@item,@grade,@descr,@uom,@qty,@rate,'','OLD','OLD');
 FETCH NEXT FROM lines INTO @item,@descr,@uom,@qty,@rate,@amount;
END;
CLOSE lines; DEALLOCATE lines;
IF NOT EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE cSRNo=@sr AND nsramt=@amt AND nPaidAmt=0 AND nPDCamt=0 AND cstatus='ACTIVE') OR (SELECT COUNT(*) FROM dbo.tSaleRetDet WHERE cSRNo=@sr)<>(SELECT COUNT(*) FROM #src) RAISERROR('Native return totals mismatch.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesReturn_MC_LIVE' AND DocumentNo=@CreditNote) UPDATE dbo.tEDITransaction SET SyncedSnapshot=@sr+'|'+@dr+'|'+@si,LastAction='INSERT',Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='SalesReturn_MC_LIVE' AND DocumentNo=@CreditNote;
ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('SalesReturn_MC_LIVE',@CreditNote,@sr+'|'+@dr+'|'+@si,'INSERT','Synced',GETDATE(),GETDATE(),0);
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('SalesReturn_MC_LIVE',@CreditNote,'INSERT','Synced',GETDATE(),'Native trigger-backed physical return');
DECLARE @initialDetail nvarchar(max);
SELECT @initialDetail=CONVERT(nvarchar(max),(SELECT RTRIM(cProdcode) item,cGood grade,RTRIM(cLoccode) loc,RTRIM(cLotnumber) lot,RTRIM(cProdDesc) descr,RTRIM(cUnit) uom,nQty qty,nprice rate,ntotal amount FROM dbo.tSaleRetDet WHERE cSRNo=@sr ORDER BY cProdcode,cGood,cLoccode,cLotnumber FOR XML RAW('line'),ROOT('details'),TYPE));
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='ReturnDetails_MC_LIVE' AND DocumentNo=@CreditNote) RAISERROR('Unexpected return detail snapshot.',16,1);
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('ReturnDetails_MC_LIVE',@CreditNote,@initialDetail,'INSERT','Synced',GETDATE(),GETDATE(),0);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='CreditApplications_MC_LIVE' AND DocumentNo=@CreditNote) RAISERROR('Unexpected credit application snapshot.',16,1);
DECLARE @appSI varchar(10),@appDate datetime,@appAmt decimal(22,2),@appAt datetime,@appBalance decimal(22,2),@appSnapshot nvarchar(max);
IF EXISTS(SELECT 1 FROM #applications) AND NOT EXISTS(SELECT 1 FROM dbo.tEDISettings WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='CreditApplications_MC_LIVE' AND Enabled=1 AND CutoverDate<=@dt AND PilotOrder IS NULL) RAISERROR('Credit application posting disabled.',16,1);
IF EXISTS(SELECT 1 FROM #applications a WHERE (SELECT COUNT(*) FROM dbo.tSIHed h WITH(UPDLOCK,HOLDLOCK) WHERE h.cSINo=a.LegacySI COLLATE DATABASE_DEFAULT AND h.cCustCode=@cust AND h.cstatus='ACTIVE' AND h.cSItype='CH' AND h.dSIDate=a.InvoiceDate AND h.nSIAmt=a.InvoiceGross AND ISNULL(h.isFOB,0)=0)<>1) RAISERROR('Initial application target mismatch.',16,1);
DECLARE initialApps CURSOR LOCAL FAST_FORWARD FOR SELECT LegacySI,InvoiceDate,DesiredAppliedAmount,LastPLECreated FROM #applications ORDER BY LegacySI;
OPEN initialApps; FETCH NEXT FROM initialApps INTO @appSI,@appDate,@appAmt,@appAt;
WHILE @@FETCH_STATUS=0 BEGIN
SET @appBalance=NULL;
SELECT @appBalance=nSIAmt-nPaidAmt-nPDCamt-nEVAT FROM dbo.tSIHed WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@appSI AND cCustCode=@cust AND cstatus='ACTIVE';
IF @appBalance IS NULL OR @appBalance<@appAmt OR @appAt IS NULL RAISERROR('Initial credit application balance invalid.',16,1);
INSERT dbo.tSaleRetDet2(cSRNo,cSINo,dSIDate,nSIamt,nAppliedAmt,dApplied,cuserid) VALUES(@sr,@appSI,@appDate,@appBalance,@appAmt,@appAt,'EDI');
IF @@ROWCOUNT<>1 RAISERROR('Initial credit application row mismatch.',16,1);
FETCH NEXT FROM initialApps INTO @appSI,@appDate,@appAmt,@appAt;
END; CLOSE initialApps; DEALLOCATE initialApps;
IF NOT EXISTS(SELECT 1 FROM dbo.tSaleRetHed WHERE cSRNo=@sr AND nPaidAmt=@amt-@cmRemaining AND nPDCamt=0) OR (SELECT COUNT(*) FROM dbo.tSaleRetDet2 WHERE cSRNo=@sr)<>(SELECT COUNT(*) FROM #applications) RAISERROR('Initial credit application result mismatch.',16,1);
SELECT @appSnapshot=CONVERT(nvarchar(max),(SELECT CONVERT(varchar(10),RTRIM(cSINo)) si,dSIDate dt,CONVERT(decimal(22,2),nSIamt) balance,CONVERT(decimal(22,2),nAppliedAmt) amt,dApplied applied FROM dbo.tSaleRetDet2 WHERE cSRNo=@sr ORDER BY cSINo FOR XML RAW('app'),ROOT('applications'),TYPE));
INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('CreditApplications_MC_LIVE',@CreditNote,@appSnapshot,'INSERT','Synced',GETDATE(),GETDATE(),0);

COMMIT; SELECT 'INSERT' EDIAction,@sr LegacySR; RETURN 10;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END