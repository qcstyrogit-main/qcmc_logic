CREATE PROCEDURE dbo.sp_EDI_ApplyCashInvoiceSubsidiary
 @LegacySI varchar(10), @ExpectedOutstanding decimal(22,2)=NULL,
 @Apply bit=0, @NewPaid decimal(22,2)=0, @NewCWT decimal(22,2)=0, @AllowZeroBackfill bit=0
AS
BEGIN
 SET NOCOUNT ON; SET XACT_ABORT ON;
 IF @@TRANCOUNT=0 OR APPLOCK_MODE('public','EDI_ReceivableCashPilot','Transaction')<>'Exclusive' RAISERROR('Cash subsidiary requires receipt transaction lock.',16,1);
 IF @LegacySI IS NULL OR @Apply IS NULL OR @AllowZeroBackfill IS NULL OR @NewPaid IS NULL OR @NewCWT IS NULL OR @NewPaid<0 OR @NewCWT<0 RAISERROR('Invalid subsidiary parameters.',16,1);
 DECLARE @gross decimal(22,2),@paid decimal(22,2),@pdc decimal(22,2),@vat decimal(22,2),@ep decimal(22,2),@ev decimal(22,2),@cust char(5),@sm char(2);
 IF (SELECT COUNT(*) FROM dbo.tSIHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@LegacySI AND cstatus='ACTIVE')<>1 OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@LegacySI) RAISERROR('Active unique staged invoice required, no live collision.',16,1);
 SELECT @gross=nSIamt,@paid=ISNULL(nPaidAmt,0),@pdc=ISNULL(nPDCamt,0),@vat=ISNULL(nEVAT,0),@cust=cCustCode,@sm=cSMCode FROM dbo.tSIHed_EDI WHERE cSINo=@LegacySI;
 IF @pdc<>0 OR EXISTS(SELECT 1 FROM dbo.tDMCMDet2_EDI WHERE cDocType='SI' AND cDocNo=@LegacySI) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2_EDI WHERE cSINo=@LegacySI) RAISERROR('Mixed cheque or direct credit applications not supported in cash pilot.',16,1);
 IF EXISTS(SELECT 1 FROM dbo.tORDet2_EDI a WHERE a.cDocType='SI' AND a.cDocNo=@LegacySI AND ((SELECT COUNT(*) FROM dbo.tORHed_EDI h JOIN dbo.tEDIReceivableDocumentMap m ON m.LegacyDocumentNo=h.cORNo AND m.LegacyDocType='OR' AND m.SourceDocType='Payment Entry' AND m.SourceCompany=N'QC Styropackaging Corporation' AND m.SourceDetailKey='' JOIN #ReceiptSourceState s ON s.doc=m.SourceDocumentNo COLLATE DATABASE_DEFAULT WHERE h.cORNo=a.cORNo AND h.cCustCode=@cust AND h.cSMCode=@sm AND ((h.cstatus='ACTIVE' AND s.ds=1) OR (h.cstatus='CANCELLED' AND s.ds=2)))<>1 OR (SELECT COUNT(*) FROM dbo.tORDet_EDI d WHERE d.cORNo=a.cORNo AND d.cCheckNo=a.cCheckNo AND (d.cType='C' OR (d.cType IN ('D','G') AND EXISTS(SELECT 1 FROM dbo.tORHed_EDI h WHERE h.cORNo=a.cORNo AND h.cstatus='CANCELLED'))))<>1 OR (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap m WHERE m.LegacyDocType='OR' AND m.LegacyDocumentNo=a.cORNo AND m.SourceDocType='Payment Entry' AND m.SourceCompany=N'QC Styropackaging Corporation')<>1 OR EXISTS(SELECT 1 FROM dbo.tORHed z WHERE z.cORNo=a.cORNo) OR a.nAmtApplied IS NULL OR a.nAmtApplied<=0 OR ISNULL(a.nevat,0)<0 OR ISNULL(a.nfob,0)<>0)) RAISERROR('Unsupported cash application, cheque or cancellation.',16,1);
 SELECT @ep=ISNULL(SUM(a.nAmtApplied),0),@ev=ISNULL(SUM(ISNULL(a.nevat,0)),0) FROM dbo.tORDet2_EDI a JOIN dbo.tORHed_EDI h ON h.cORNo=a.cORNo AND h.cstatus='ACTIVE' WHERE a.cDocType='SI' AND a.cDocNo=@LegacySI;
 IF (SELECT COUNT(*) FROM dbo.tORDet2_EDI a JOIN dbo.tORHed_EDI h ON h.cORNo=a.cORNo AND h.cstatus='ACTIVE' WHERE a.cDocType='SI' AND a.cDocNo=@LegacySI AND ISNULL(a.nevat,0)>0)>1 RAISERROR('QC multiple CWT applications require review.',16,1);
 IF @ep+@ev>@gross OR (@ExpectedOutstanding IS NOT NULL AND @ExpectedOutstanding<>@gross-@ep-@ev) RAISERROR('Cash applications do not reconcile to source invoice outstanding.',16,1);
 IF NOT (@paid=@ep-@NewPaid AND @vat=@ev-@NewCWT) AND NOT (@AllowZeroBackfill=1 AND @NewPaid=0 AND @NewCWT=0 AND @paid=0 AND @vat=0) RAISERROR('Existing subsidiary differs from verified cash baseline.',16,1);
 IF @Apply=1 BEGIN
 UPDATE dbo.tSIHed_EDI SET nPaidAmt=@ep,nEVAT=@ev WHERE cSINo=@LegacySI AND cstatus='ACTIVE' AND (ISNULL(nPaidAmt,0)<>@ep OR ISNULL(nEVAT,0)<>@ev);
 IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@LegacySI AND nPaidAmt=@ep AND ISNULL(nPDCamt,0)=0 AND nEVAT=@ev) RAISERROR('Cash subsidiary verification failed.',16,1);
 END;
END
