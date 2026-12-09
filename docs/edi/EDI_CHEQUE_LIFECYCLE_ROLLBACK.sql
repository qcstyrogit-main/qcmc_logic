CREATE PROCEDURE dbo.sp_EDI_TestChequeLifecycleRollback AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
DECLARE @or varchar(10),@si varchar(10),@co nvarchar(140),@lock int,@err nvarchar(2048),@amt decimal(22,2),@dt datetime,@wh varchar(5);
SET @or=CASE WHEN DB_NAME()='ARIS' THEN 'QOR9999999' ELSE 'MOR9999999' END;
SET @si='EDIPDCTEST'; SET @amt=100; SET @dt=DATEADD(day,DATEDIFF(day,0,GETDATE()),0);
SET @co=CASE WHEN DB_NAME()='ARIS' THEN N'QC Styropackaging Corporation' ELSE N'Multiplast Corporation' END;
SET @wh=CASE WHEN DB_NAME()='ARIS' THEN 'QCEDS' ELSE 'MULTI' END;
IF @@TRANCOUNT<>0 BEGIN RAISERROR('Standalone test required',16,1); RETURN; END;
BEGIN TRY
BEGIN TRAN;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Lock unavailable',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORHed WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tORHed_EDI WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tORDet_EDI WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tORDet2_EDI WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@or OR SourceDocumentNo='EDI-PDC-ROLLBACK-FIXTURE') RAISERROR('Synthetic fixture collision',16,1);
-- Clone a staging invoice header into a temp table, then generate an explicit column list for insertion.
SELECT TOP 1 * INTO #si FROM dbo.tSIHed_EDI WHERE cstatus='ACTIVE';
IF @@ROWCOUNT<>1 RAISERROR('No staging invoice template',16,1);
UPDATE #si SET cSINo=@si,nSIAmt=@amt,nPaidAmt=0,npdcamt=@amt,nevat=0;
DECLARE @cols nvarchar(max),@q nvarchar(max);
SET @cols=N'';
SELECT @cols=@cols+CASE WHEN LEN(@cols)=0 THEN N'' ELSE N',' END+QUOTENAME(name) FROM sys.columns WHERE object_id=OBJECT_ID('dbo.tSIHed_EDI') AND is_identity=0 AND is_computed=0 AND system_type_id<>189 ORDER BY column_id;
SET @q=N'INSERT dbo.tSIHed_EDI('+@cols+N') SELECT '+@cols+N' FROM #si';
EXEC sp_executesql @q;
DECLARE @cust varchar(5),@sm char(2),@sidate datetime;
SELECT @cust=cCustCode,@sm=cSMCode,@sidate=dSIDate FROM dbo.tSIHed_EDI WHERE cSINo=@si;
INSERT dbo.tEDIReceivableDocumentMap(SourceCompany,SourceDocType,SourceDocumentNo,SourceDetailKey,LegacyDocType,LegacyDocumentNo) VALUES(@co,'Payment Entry','EDI-PDC-ROLLBACK-FIXTURE','','OR',@or);
INSERT dbo.tORHed_EDI(cORNo,dORDate,cCustCode,cSMCode,cWhouse,cuserid,dentry,cstatus,nevat,cremarks) VALUES(@or,DATEADD(day,-1,@dt),@cust,@sm,@wh,'EDI',GETDATE(),'ACTIVE',0,'Cheque pilot staging only');
INSERT dbo.tORDet_EDI(cORNo,cCheckNo,cBankCode,dCheckDate,nAmt,nAppliedAmt,cType,cadvance) VALUES(@or,'TESTPDCROLLBACK','MB',@dt,@amt,@amt,'D','');
INSERT dbo.tORDet2_EDI(cORNo,cCheckNo,cDocType,cDocNo,dDocDate,nDocBalance,nAmtApplied,nevat,nnetamt,ccustcode,csmcode,nfob,dApplied,cAppBy) VALUES(@or,'TESTPDCROLLBACK','SI',@si,@sidate,@amt,@amt,0,@amt,@cust,@sm,0,@dt,'EDI');
EXEC dbo.sp_EDI_ChequeMaturityPilot @LegacyOR=@or,@AsOfDate=@dt,@Stage=1;
IF NOT EXISTS(SELECT 1 FROM dbo.tORDet_EDI WHERE cORNo=@or AND cType='G' AND dDateCleared=@dt) OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND nPaidAmt=@amt AND npdcamt=0) RAISERROR('Maturity state mismatch',16,1);
EXEC dbo.sp_EDI_ChequeMaturityPilot @LegacyOR=@or,@AsOfDate=@dt,@Stage=1;
IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND nPaidAmt=@amt AND npdcamt=0) RAISERROR('Replay changed balances',16,1);
EXEC dbo.sp_EDI_ChequeBouncePilot @LegacyOR=@or,@Stage=1;
IF NOT EXISTS(SELECT 1 FROM dbo.tORDet_EDI WHERE cORNo=@or AND cType='B') OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND nPaidAmt=0 AND npdcamt=0) RAISERROR('Bounce state mismatch',16,1);
EXEC dbo.sp_EDI_ChequeBouncePilot @LegacyOR=@or,@Stage=1;
IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si AND nPaidAmt=0 AND npdcamt=0) RAISERROR('Bounce replay changed balances',16,1);
ROLLBACK;
IF EXISTS(SELECT 1 FROM dbo.tORHed_EDI WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tORDet_EDI WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tORDet2_EDI WHERE cORNo=@or) OR EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@or) RAISERROR('Rollback residue',16,1);
SELECT 'PASS' Result,'D to G to B and replay; rolled back' Test;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH
END