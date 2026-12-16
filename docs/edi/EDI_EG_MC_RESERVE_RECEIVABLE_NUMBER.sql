CREATE PROCEDURE dbo.sp_EDI_EG_ReserveReceivableNumber
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */

 @SourceCompany nvarchar(140), @SourceDocType varchar(40), @SourceDocumentNo nvarchar(140), @SourceDetailKey nvarchar(140)='', @LegacyDocType varchar(2), @PreferredNumber varchar(140)=NULL, @Reserve bit=0
AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF @SourceCompany IS NULL OR @SourceDocType IS NULL OR NULLIF(LTRIM(RTRIM(@SourceDocumentNo)),'') IS NULL OR @SourceDetailKey IS NULL OR @LegacyDocType NOT IN ('OR','CM','DM','SR') BEGIN RAISERROR('Invalid source identity',16,1); RETURN; END;
IF (DB_NAME()='ARIS' AND @SourceCompany<>'QC Styropackaging Corporation') OR (DB_NAME()='ARISMC' AND @SourceCompany<>'Multiplast Corporation') BEGIN RAISERROR('Company mismatch',16,1); RETURN; END;
DECLARE @candidate varchar(10),@prefix varchar(3),@seq int,@lock int,@existing varchar(10),@err nvarchar(2048),@occupied bit;
SET @prefix=CASE WHEN DB_NAME()='ARIS' THEN 'Q' ELSE 'M' END+@LegacyDocType;
BEGIN TRY
BEGIN TRANSACTION;
EXEC @lock=sys.sp_getapplock @Resource='EDI_ReceivableNumberReservation',@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
IF @lock<0 RAISERROR('Number reservation lock unavailable',16,1);
SELECT @existing=LegacyDocumentNo FROM dbo.tEDIReceivableDocumentMap WITH(UPDLOCK,HOLDLOCK) WHERE SourceCompany=@SourceCompany AND SourceDocType=@SourceDocType AND SourceDocumentNo=@SourceDocumentNo AND SourceDetailKey=@SourceDetailKey AND LegacyDocType=@LegacyDocType;
IF @existing IS NOT NULL BEGIN COMMIT; SELECT @existing AS LegacyDocumentNo,'REUSE' AS EDIAction; RETURN; END;
SET @seq=0;
-- New mappings use the company-specific generated series. Preferred reference is not the allocation key.
WHILE 1=1
BEGIN
IF @candidate IS NULL BEGIN SET @seq=@seq+1; IF @seq>9999999 RAISERROR('Number series exhausted',16,1); SET @candidate=@prefix+RIGHT('0000000'+CONVERT(varchar(7),@seq),7); END;
SET @occupied=0;
IF EXISTS(SELECT 1 FROM ARIS.dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tEDIReceivableDocumentMap WHERE LegacyDocumentNo=@candidate) SET @occupied=1;
IF @LegacyDocType='OR' AND (EXISTS(SELECT 1 FROM ARIS.dbo.tORHed WHERE cORNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tORHed WHERE cORNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tORHed_EDI WHERE cORNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tORHed_EDI WHERE cORNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tORDet_EDI WHERE cORNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tORDet_EDI WHERE cORNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tORDet2_EDI WHERE cORNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tORDet2_EDI WHERE cORNo=@candidate)) SET @occupied=1;
IF @LegacyDocType IN ('CM','DM') AND (EXISTS(SELECT 1 FROM ARIS.dbo.tDMCMHed WHERE cMemoNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tDMCMHed WHERE cMemoNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tDMCMHed_EDI WHERE cMemoNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tDMCMHed_EDI WHERE cMemoNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tDMCMDet_EDI WHERE cMemoNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tDMCMDet_EDI WHERE cMemoNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tDMCMDet2_EDI WHERE cMemoNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tDMCMDet2_EDI WHERE cMemoNo=@candidate)) SET @occupied=1;
IF @LegacyDocType='SR' AND (EXISTS(SELECT 1 FROM ARIS.dbo.tSaleRetHed WHERE cSRNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tSaleRetHed WHERE cSRNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tSaleRetHed_EDI WHERE cSRNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tSaleRetHed_EDI WHERE cSRNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tSaleRetDet_EDI WHERE cSRNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tSaleRetDet_EDI WHERE cSRNo=@candidate) OR EXISTS(SELECT 1 FROM ARIS.dbo.tSaleRetDet2_EDI WHERE cSRNo=@candidate) OR EXISTS(SELECT 1 FROM ARISMC.dbo.tSaleRetDet2_EDI WHERE cSRNo=@candidate)) SET @occupied=1;
IF @occupied=0 BREAK;
SET @candidate=NULL;
END;
IF @Reserve=1 INSERT dbo.tEDIReceivableDocumentMap(SourceCompany,SourceDocType,SourceDocumentNo,SourceDetailKey,LegacyDocType,LegacyDocumentNo) VALUES(@SourceCompany,@SourceDocType,@SourceDocumentNo,@SourceDetailKey,@LegacyDocType,@candidate);
COMMIT;
SELECT @candidate AS LegacyDocumentNo,CASE WHEN @Reserve=1 THEN 'RESERVED' ELSE 'PREVIEW' END AS EDIAction;
END TRY
BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END
