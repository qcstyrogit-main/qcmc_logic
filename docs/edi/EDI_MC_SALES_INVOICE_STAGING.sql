CREATE PROCEDURE dbo.sp_EDI_SalesInvoice @SalesInvoice varchar(140), @PreviewDraft bit=0, @AdoptPilot bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON; SET ARITHABORT ON;
IF @SalesInvoice IS NULL OR @SalesInvoice LIKE '%[^a-zA-Z0-9-]%' BEGIN RAISERROR('Invalid document',16,1); RETURN; END;
CREATE TABLE #h(si varchar(140),dr varchar(140),cust varchar(140),company varchar(140),dt datetime,created datetime,modified datetime,po varchar(140),addr varchar(1000),currency varchar(20),exrate decimal(28,9),total decimal(28,9),grand decimal(28,9),tax decimal(28,9),discount decimal(28,9),ds int,ret int,opening varchar(10),wh varchar(140),terms int,pos int);
CREATE TABLE #d(item varchar(140),descr varchar(500),uom varchar(140),qty decimal(28,9),conv decimal(28,9),rate decimal(28,12),amount decimal(28,9),disc decimal(28,9),dr varchar(140),wh varchar(140));
DECLARE @r nvarchar(max),@q nvarchar(max),@si varchar(10),@dr varchar(10),@sm char(2),@wh char(5),@ds int;
SET @r=N'SELECT s.custom_invoice_number,s.custom_delivery_number,c.custom_legacy_mc_code,s.company,s.posting_date,s.creation,s.modified,s.po_no,CAST(LEFT(s.address_display,1000) AS CHAR(1000)),s.currency,s.conversion_rate,s.total,s.grand_total,s.total_taxes_and_charges,s.discount_amount,s.docstatus,s.is_return,s.is_opening,s.set_warehouse,(SELECT MAX(p.credit_days) FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabPayment Schedule'+NCHAR(96)+N' p WHERE p.parent=s.name AND p.parenttype=''Sales Invoice''),s.is_pos FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice'+NCHAR(96)+N' s LEFT JOIN '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabCustomer'+NCHAR(96)+N' c ON c.name=s.customer WHERE s.name='''+@SalesInvoice+'''';
SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+''')'; INSERT #h EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)=1 AND EXISTS(SELECT 1 FROM #h WHERE ds=2)
BEGIN
IF EXISTS(SELECT 1 FROM #h WHERE company<>'Multiplast Corporation' OR company IS NULL OR ISNULL(LEN(si),0) NOT BETWEEN 1 AND 10) BEGIN RAISERROR('Unsupported cancelled SI identity',16,1); RETURN; END;
SELECT @si=si FROM #h;
DECLARE @cancelOld nvarchar(max),@cancelAction varchar(12),@cancelStatus varchar(20),@cancelLock int,@cancelErr nvarchar(2048);
BEGIN TRY
BEGIN TRANSACTION;
EXEC @cancelLock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @cancelLock<0 RAISERROR('Receipt lock unavailable',16,1);
EXEC @cancelLock=sys.sp_getapplock @Resource='EDI_SalesInvoice_MC_WSL',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @cancelLock<0 RAISERROR('EDI lock unavailable',16,1);
SELECT @cancelOld=SyncedSnapshot,@cancelAction=LastAction,@cancelStatus=Status FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo=@SalesInvoice;
IF EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si) RAISERROR('Live legacy number collision; manual review required',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo<>@SalesInvoice AND SyncedSnapshot IS NOT NULL AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) RAISERROR('Number owned by another document',16,1);
IF @cancelOld IS NULL
BEGIN
IF EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tSIDet_EDI WHERE cSINo=@si) RAISERROR('Untracked staging invoice; manual review required',16,1);
COMMIT; SELECT 'SKIP' AS EDIAction; RETURN;
END;
IF LEFT(@cancelOld,CHARINDEX('|',@cancelOld+'|')-1)<>@si RAISERROR('Legacy number changed; manual review required',16,1);
IF (SELECT COUNT(*) FROM dbo.tSIHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@si)<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tSIDet_EDI WHERE cSINo=@si) RAISERROR('Missing or duplicate staged invoice; manual review required',16,1);
IF EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND (ISNULL(nPaidAmt,0)<>0 OR ISNULL(npdcamt,0)<>0 OR ISNULL(nEVAT,0)<>0 OR ISNULL(nprcntevat,0)<>0)) RAISERROR('Collection values present; manual review required',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORDet2 d LEFT JOIN dbo.tORHed h ON h.cORNo=d.cORNo WHERE d.cDocType='SI' AND d.cDocNo=@si AND (h.cORNo IS NULL OR ISNULL(h.cstatus,'')<>'CANCELLED')) OR EXISTS(SELECT 1 FROM dbo.tORDet2_EDI d LEFT JOIN dbo.tORHed_EDI h ON h.cORNo=d.cORNo WHERE d.cDocType='SI' AND d.cDocNo=@si AND (h.cORNo IS NULL OR ISNULL(h.cstatus,'')<>'CANCELLED')) RAISERROR('Receipt application exists; cancel or reconcile collection first',16,1);
IF @cancelAction='CANCEL' AND @cancelStatus='Synced'
BEGIN
IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND cstatus='CANCELLED') RAISERROR('Cancellation staging mismatch; manual review required',16,1);
COMMIT; SELECT 'SKIP' AS EDIAction; RETURN;
END;
IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND cstatus IN ('ACTIVE','EDI DRAFT')) RAISERROR('Unexpected invoice staging status',16,1);
UPDATE dbo.tSIHed_EDI SET cstatus='CANCELLED',dmodidate=(SELECT modified FROM #h),cmodiby='EDI' WHERE cSINo=@si;
UPDATE dbo.tEDITransaction SET LastAction='CANCEL',Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo=@SalesInvoice;
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('SalesInvoice_MC_WSL',@SalesInvoice,'CANCEL','Synced',GETDATE(),'Invoice cancellation; original snapshot and detail retained');
COMMIT; SELECT 'CANCEL' AS EDIAction; RETURN;
END TRY
BEGIN CATCH
IF XACT_STATE()<>0 ROLLBACK;
SET @cancelErr=ERROR_MESSAGE(); RAISERROR('%s',16,1,@cancelErr); RETURN;
END CATCH;
END;
SET @r=N'SELECT i.item_code,CAST(LEFT(i.item_name,500) AS CHAR(500)),i.uom,i.qty,i.conversion_factor,i.rate,i.amount,i.discount_percentage,d.custom_dr_number,i.warehouse FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice Item'+NCHAR(96)+N' i LEFT JOIN '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabDelivery Note'+NCHAR(96)+N' d ON d.name=i.delivery_note WHERE i.parent='''+@SalesInvoice+''' ORDER BY i.idx';
SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+''')'; INSERT #d EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #h)<>1 OR NOT EXISTS(SELECT 1 FROM #d) OR EXISTS(SELECT 1 FROM #h WHERE (ds<>1 AND NOT(ds=0 AND @PreviewDraft=1)) OR ret<>0 OR opening<>'No' OR company<>'Multiplast Corporation' OR currency<>'PHP' OR exrate<>1 OR tax<>0 OR discount<>0 OR ISNULL(LEN(si),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(dr),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(cust),0) NOT BETWEEN 1 AND 5 OR LEN(ISNULL(po,''))>20 OR terms IS NULL OR pos<>0) BEGIN RAISERROR('Unsupported SI header',16,1); RETURN; END;
IF EXISTS(SELECT 1 FROM #d WHERE ISNULL(LEN(item),0) NOT BETWEEN 1 AND 10 OR ISNULL(LEN(uom),0) NOT BETWEEN 1 AND 6 OR LEN(descr)>60 OR qty<=0 OR conv<>1 OR disc<>0 OR ABS(qty*rate-amount)>.01) BEGIN RAISERROR('Unsupported SI detail',16,1); RETURN; END;
SELECT @si=si,@dr=dr,@ds=ds FROM #h;
SELECT @wh=MAX(s.LegacyWarehouse) FROM dbo.tEDISettings s JOIN #h h ON s.SourceWarehouse=h.wh COLLATE DATABASE_DEFAULT WHERE s.IntegrationName='SalesInvoice_MC_WSL';
SELECT @sm=MAX(m.cSMcode) FROM dbo.MCustomer m JOIN #h h ON m.cCustCode=h.cust COLLATE DATABASE_DEFAULT;
IF @wh IS NULL OR @sm IS NULL OR EXISTS(SELECT 1 FROM #d d CROSS JOIN #h h WHERE ISNULL(d.wh,'')<>h.wh OR ISNULL(d.dr,'')<>h.dr) OR EXISTS(SELECT 1 FROM #h WHERE ABS(grand-(SELECT SUM(amount) FROM #d))>.01) BEGIN RAISERROR('Mapping, DR reference or totals invalid',16,1); RETURN; END;
DECLARE @snap nvarchar(max),@old nvarchar(max),@prior varchar(20),@action varchar(12),@lock int,@resource nvarchar(255),@err nvarchar(2048);
SELECT @snap=CONVERT(nvarchar(max),(SELECT @si AS legacy_number,@wh AS warehouse,@sm AS salesman,(SELECT * FROM #h FOR XML RAW('header'),TYPE),(SELECT * FROM #d ORDER BY item,descr,qty,rate,amount FOR XML RAW('item'),TYPE) FOR XML RAW('snapshot'),TYPE));
SET @snap=CONVERT(nvarchar(10),@si)+N'|'+@snap;
BEGIN TRY
BEGIN TRANSACTION;
SET @resource='EDI_SalesInvoice_MC_WSL';
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Receipt lock unavailable',16,1);
EXEC @lock=sys.sp_getapplock @Resource=@resource,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('EDI lock unavailable',16,1);
SELECT @old=SyncedSnapshot,@prior=Status FROM dbo.tEDITransaction WITH(UPDLOCK,HOLDLOCK) WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo=@SalesInvoice;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo=@SalesInvoice AND LastAction='CANCEL' AND Status='Synced') RAISERROR('Cancelled invoice cannot be reactivated',16,1);
IF @old IS NOT NULL AND LEFT(@old,CHARINDEX('|',@old+'|')-1)<>@si RAISERROR('Legacy number changed; manual review required',16,1);
IF EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si) RAISERROR('Live legacy number collision',16,1);
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo<>@SalesInvoice AND SyncedSnapshot IS NOT NULL AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@si) RAISERROR('Number owned by another document',16,1);
IF @old IS NOT NULL AND @prior='Synced' AND CONVERT(varbinary(max),@old)=CONVERT(varbinary(max),@snap) AND EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si) BEGIN COMMIT; SELECT 'SKIP' AS EDIAction; RETURN; END;
-- Payment submission may update only the source invoice modification timestamp.
IF @old IS NOT NULL AND @prior='Synced' AND @ds=1 AND EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND cstatus='ACTIVE') AND EXISTS(SELECT 1 FROM dbo.tORDet2_EDI WHERE cDocType='SI' AND cDocNo=@si)
BEGIN
 DECLARE @oldStart int,@newStart int,@oldEnd int,@newEnd int,@oldHeader int,@newHeader int,@oldHeaderEnd int,@newHeaderEnd int;
 SET @oldHeader=CHARINDEX('<header ',@old); SET @newHeader=CHARINDEX('<header ',@snap);
 SET @oldHeaderEnd=CHARINDEX('>',@old,@oldHeader); SET @newHeaderEnd=CHARINDEX('>',@snap,@newHeader);
 SET @oldStart=CHARINDEX(' modified='+NCHAR(34),@old,@oldHeader); SET @newStart=CHARINDEX(' modified='+NCHAR(34),@snap,@newHeader);
 SET @oldEnd=CHARINDEX(NCHAR(34),@old,@oldStart+11); SET @newEnd=CHARINDEX(NCHAR(34),@snap,@newStart+11);
 IF @oldHeader>0 AND @newHeader>0 AND @oldStart>@oldHeader AND @newStart>@newHeader AND @oldEnd>@oldStart AND @newEnd>@newStart AND @oldEnd<@oldHeaderEnd AND @newEnd<@newHeaderEnd
 AND CONVERT(varbinary(max),STUFF(@old,@oldStart,@oldEnd-@oldStart+1,''))=CONVERT(varbinary(max),STUFF(@snap,@newStart,@newEnd-@newStart+1,''))
 BEGIN COMMIT; SELECT 'SKIP' AS EDIAction; RETURN; END;
END;
SET @action='INSERT';
IF EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si)
BEGIN
IF @old IS NULL AND NOT(@AdoptPilot=1 AND @SalesInvoice IN ('ACC-SINV-2026-00030','ACC-SINV-2026-00031')) RAISERROR('Untracked staging record; manual review required',16,1);
IF EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND (nPaidAmt<>0 OR npdcamt<>0 OR nEVAT<>0 OR nprcntevat<>0)) RAISERROR('Collection values present; manual review required',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORDet2 d LEFT JOIN dbo.tORHed h ON h.cORNo=d.cORNo WHERE d.cDocType='SI' AND d.cDocNo=@si AND (h.cORNo IS NULL OR ISNULL(h.cstatus,'')<>'CANCELLED')) OR EXISTS(SELECT 1 FROM dbo.tORDet2_EDI d LEFT JOIN dbo.tORHed_EDI h ON h.cORNo=d.cORNo WHERE d.cDocType='SI' AND d.cDocNo=@si AND (h.cORNo IS NULL OR ISNULL(h.cstatus,'')<>'CANCELLED')) RAISERROR('Receipt application exists; cancel or reconcile collection first',16,1);
DELETE dbo.tSIDet_EDI WHERE cSINo=@si;
DELETE dbo.tSIHed_EDI WHERE cSINo=@si;
SET @action='UPDATE';
END;
INSERT dbo.tSIHed_EDI(cSINO,dSIDate,cSItype,cCustRefPO,cWHCode,cCustCode,cAddress,cSMcode,nterms,cDRNO,nDiscnt,cCurrency,nrate,nprcntevat,nSItrueamt,nSIAmt,isFOB,nFob,nEVAT,nPaidAmt,npdcamt,cstatus,dentry,cuserid,dmodidate,cmodiby,printed)
SELECT si,dt,'CH',po,@wh,cust,LEFT(addr,100),@sm,terms,dr,0,'P',exrate,0,0,grand,0,0,0,0,0,CASE WHEN ds=0 THEN 'EDI DRAFT' ELSE 'ACTIVE' END,created,'EDI',modified,'EDI','NO' FROM #h;
INSERT dbo.tSIDet_EDI(cSINo,cprodcode,cproddesc,cunit,nqty,nsrp,ndiscnt,ncost,ntotal,nsrpadj,nconversion,nStdPrice,nLowestPrice,nqtyinpacks,nAmount,nPrice)
SELECT @si,item,descr,uom,qty,rate,0,0,amount,0,conv,0,0,0,0,0 FROM #d;
IF EXISTS(SELECT 1 FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo=@SalesInvoice)
UPDATE dbo.tEDITransaction SET SyncedSnapshot=@snap,LastAction=@action,Status='Synced',LastSyncDate=GETDATE(),LastAttemptDate=GETDATE(),RetryCount=0,ErrorMessage=NULL WHERE IntegrationName='SalesInvoice_MC_WSL' AND DocumentNo=@SalesInvoice;
ELSE INSERT dbo.tEDITransaction(IntegrationName,DocumentNo,SyncedSnapshot,LastAction,Status,LastSyncDate,LastAttemptDate,RetryCount) VALUES('SalesInvoice_MC_WSL',@SalesInvoice,@snap,@action,'Synced',GETDATE(),GETDATE(),0);
INSERT dbo.tEDITransactionLog(IntegrationName,DocumentNo,Action,Status,LogDate,Message) VALUES('SalesInvoice_MC_WSL',@SalesInvoice,@action,'Synced',GETDATE(),'Staging synchronization');
COMMIT;
SELECT @action AS EDIAction;
END TRY
BEGIN CATCH
IF XACT_STATE()<>0 ROLLBACK;
SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err);
END CATCH;
END
