CREATE PROCEDURE dbo.sp_EDI_ChequeBouncePilot @LegacyOR varchar(10), @Stage bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
DECLARE @lock int,@si varchar(10),@amt decimal(22,2),@type char(1),@err nvarchar(2048);
BEGIN TRY
BEGIN TRAN;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableCashPilot',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Lock unavailable',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORHed WHERE cORNo=@LegacyOR) RAISERROR('Live OR collision',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@LegacyOR AND LegacyDocType='OR' AND SourceDocType='Payment Entry') RAISERROR('Missing EDI ownership',16,1);
IF (SELECT COUNT(*) FROM dbo.tORDet_EDI WHERE cORNo=@LegacyOR)<>1 OR (SELECT COUNT(*) FROM dbo.tORDet2_EDI WHERE cORNo=@LegacyOR)<>1 RAISERROR('Single instrument/application required',16,1);
SELECT @si=a.cDocNo,@amt=a.nAmtApplied,@type=d.cType FROM dbo.tORHed_EDI h JOIN dbo.tORDet_EDI d ON d.cORNo=h.cORNo JOIN dbo.tORDet2_EDI a ON a.cORNo=d.cORNo AND a.cCheckNo=d.cCheckNo WHERE h.cORNo=@LegacyOR AND h.cstatus='ACTIVE' AND h.nevat=0 AND h.cremarks='Cheque pilot staging only' AND a.cDocType='SI' AND a.nevat=0 AND a.nAmtApplied=d.nAmt AND d.nAmt=d.nAppliedAmt AND a.nAmtApplied>0;
IF @si IS NULL OR @type NOT IN ('C','G','B') RAISERROR('Only current or matured cheque bounce supported',16,1);
IF EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@si) OR EXISTS(SELECT 1 FROM dbo.tORDet2_EDI WHERE cDocType='SI' AND cDocNo=@si AND cORNo<>@LegacyOR) RAISERROR('Shared or live invoice; review required',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@si AND cstatus='ACTIVE' AND nSIAmt=@amt AND ISNULL(nevat,0)=0 AND nPaidAmt=CASE WHEN @type='B' THEN 0 ELSE @amt END AND npdcamt=0) RAISERROR('Invoice subsidiary mismatch',16,1);
IF @type='B' BEGIN COMMIT; SELECT 'SKIP' EDIAction,@LegacyOR LegacyOR,@si LegacySI; RETURN; END;
IF @Stage=0 BEGIN COMMIT; SELECT 'PREVIEW' EDIAction,@LegacyOR LegacyOR,@si LegacySI,@amt Amount; RETURN; END;
-- Synthetic rollback acceptance only; real bounce source evidence not yet implemented.
IF @@TRANCOUNT<>2 OR NOT EXISTS(SELECT 1 FROM dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@LegacyOR AND SourceDocumentNo='EDI-PDC-ROLLBACK-FIXTURE') RAISERROR('Bounce staging restricted to rollback fixture pending source evidence',16,1);
UPDATE dbo.tORDet_EDI SET cType='B' WHERE cORNo=@LegacyOR AND cType=@type;
IF @@ROWCOUNT<>1 RAISERROR('Instrument update mismatch',16,1);
UPDATE dbo.tSIHed_EDI SET nPaidAmt=nPaidAmt-@amt WHERE cSINo=@si;
IF @@ROWCOUNT<>1 RAISERROR('Invoice update mismatch',16,1);
COMMIT; SELECT 'UPDATE' EDIAction,@LegacyOR LegacyOR,@si LegacySI,@amt Amount;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH
END