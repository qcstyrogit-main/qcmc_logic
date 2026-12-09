CREATE PROCEDURE dbo.sp_EDI_ReconcileInvoiceCollections @LegacySI varchar(10), @TestRollback bit=0 AS
BEGIN
SET NOCOUNT ON; SET XACT_ABORT ON;
IF NULLIF(RTRIM(@LegacySI),'') IS NULL BEGIN RAISERROR('Invoice number required.',16,1); RETURN; END;
IF @TestRollback NOT IN (0,1) OR @TestRollback IS NULL OR @@TRANCOUNT<>0 BEGIN RAISERROR('Standalone execution required.',16,1); RETURN; END;
DECLARE @gross decimal(22,2), @paid decimal(22,2),@pdc decimal(22,2),@vat decimal(22,2),@expectedPaid decimal(22,2),@expectedPDC decimal(22,2),@expectedVAT decimal(22,2),@source varchar(140),@r nvarchar(max),@q nvarchar(max),@err nvarchar(2048),@cust char(5),@sm char(2);
CREATE TABLE #source (doc varchar(140),grand decimal(28,9),outstanding decimal(28,9));
SELECT @source=MAX(DocumentNo) FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_QC_WSL' AND Status='Synced' AND LastAction<>'CANCEL' AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@LegacySI;
IF @source IS NULL OR @source LIKE '%[^A-Za-z0-9-]%' OR (SELECT COUNT(*) FROM dbo.tEDITransaction WHERE IntegrationName='SalesInvoice_QC_WSL' AND Status='Synced' AND LastAction<>'CANCEL' AND LEFT(SyncedSnapshot,CHARINDEX('|',SyncedSnapshot+'|')-1)=@LegacySI)<>1 BEGIN RAISERROR('Unique tracked staging invoice required.',16,1); RETURN; END;
SET @r=N'SELECT name,grand_total,outstanding_amount FROM '+NCHAR(96)+N'_796697cd743ac4b2'+NCHAR(96)+N'.'+NCHAR(96)+N'tabSales Invoice'+NCHAR(96)+N' WHERE name='''+@source+''' AND company=''QC Styropackaging Corporation'' AND docstatus=1 AND is_return=0';
SET @q=N'SELECT * FROM OPENQUERY(ERYK_WSL, '''+REPLACE(@r,'''','''''')+''')'; INSERT #source EXEC sp_executesql @q;
IF (SELECT COUNT(*) FROM #source)<>1 BEGIN RAISERROR('Source invoice not uniquely found.',16,1); RETURN; END;
BEGIN TRY
BEGIN TRANSACTION;
IF (SELECT COUNT(*) FROM dbo.tSIHed_EDI WITH(UPDLOCK,HOLDLOCK) WHERE cSINo=@LegacySI AND cstatus='ACTIVE')<>1 OR EXISTS(SELECT 1 FROM dbo.tSIHed WHERE cSINo=@LegacySI) RAISERROR('Active staging invoice required with no live collision.',16,1);
SELECT @gross=nSIamt,@paid=ISNULL(nPaidAmt,0),@pdc=ISNULL(nPDCamt,0),@vat=ISNULL(nEVAT,0),@cust=cCustCode,@sm=cSMCode FROM dbo.tSIHed_EDI WHERE cSINo=@LegacySI;
IF EXISTS(SELECT 1 FROM dbo.tDMCMDet2_EDI WHERE cDocType='SI' AND cDocNo=@LegacySI) OR EXISTS(SELECT 1 FROM dbo.tSaleRetDet2_EDI WHERE cSINo=@LegacySI) RAISERROR('Separate direct credit applications not supported yet.',16,1);
IF EXISTS(SELECT 1 FROM dbo.tORDet2_EDI a WHERE a.cDocType='SI' AND a.cDocNo=@LegacySI AND ((SELECT COUNT(*) FROM dbo.tORHed_EDI h WHERE h.cORNo=a.cORNo AND h.cstatus='ACTIVE' AND h.cCustCode=@cust AND h.cSMCode=@sm)<>1 OR (SELECT COUNT(*) FROM dbo.tORDet_EDI d WHERE d.cORNo=a.cORNo AND d.cCheckNo=a.cCheckNo AND d.cType IN ('C','D','G'))<>1 OR (SELECT COUNT(*) FROM dbo.tEDIReceivableDocumentMap m WHERE m.LegacyDocType='OR' AND m.LegacyDocumentNo=a.cORNo AND m.SourceDocType='Payment Entry' AND m.SourceCompany=N'QC Styropackaging Corporation')<>1 OR EXISTS(SELECT 1 FROM dbo.tORHed z WHERE z.cORNo=a.cORNo) OR a.nAmtApplied IS NULL OR a.nAmtApplied<=0 OR ISNULL(a.nevat,0)<0 OR ISNULL(a.nfob,0)<>0)) RAISERROR('Unsupported or ambiguous receipt application.',16,1);
SELECT @expectedPaid=ISNULL(SUM(CASE WHEN d.cType IN ('C','G') THEN a.nAmtApplied ELSE 0 END),0),@expectedPDC=ISNULL(SUM(CASE WHEN d.cType='D' THEN a.nAmtApplied ELSE 0 END),0),@expectedVAT=ISNULL(SUM(ISNULL(a.nevat,0)),0) FROM dbo.tORDet2_EDI a JOIN dbo.tORHed_EDI h ON h.cORNo=a.cORNo AND h.cstatus='ACTIVE' JOIN dbo.tORDet_EDI d ON d.cORNo=a.cORNo AND d.cCheckNo=a.cCheckNo WHERE a.cDocType='SI' AND a.cDocNo=@LegacySI;
IF (SELECT COUNT(*) FROM dbo.tORDet2_EDI WHERE cDocType='SI' AND cDocNo=@LegacySI AND ISNULL(nevat,0)>0)>1 RAISERROR('QC first-nonzero CWT rule requires manual review of multiple CWT applications.',16,1);
IF @expectedPaid+@expectedPDC+@expectedVAT>@gross OR EXISTS(SELECT 1 FROM #source WHERE grand<>@gross OR outstanding<>@gross-@expectedPaid-@expectedPDC-@expectedVAT) RAISERROR('ERP invoice outstanding and staged receipt applications do not reconcile.',16,1);
IF @TestRollback=0
BEGIN
COMMIT;
SELECT @LegacySI AS LegacySI,@source AS SourceSI,@gross AS Gross,@paid AS CurrentPaid,@expectedPaid AS ExpectedPaid,@pdc AS CurrentPDC,@expectedPDC AS ExpectedPDC,@vat AS CurrentCWT,@expectedVAT AS ExpectedCWT,@gross-@expectedPaid-@expectedPDC-@expectedVAT AS ExpectedOutstanding,CASE WHEN @paid=@expectedPaid AND @pdc=@expectedPDC AND @vat=@expectedVAT THEN 'MATCH' ELSE 'SUBSIDIARY_MISMATCH' END AS Result;
RETURN;
END;
UPDATE dbo.tSIHed_EDI SET nPaidAmt=@expectedPaid,nPDCamt=@expectedPDC,nEVAT=@expectedVAT WHERE cSINo=@LegacySI AND cstatus='ACTIVE';
IF @@ROWCOUNT<>1 OR NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@LegacySI AND nPaidAmt=@expectedPaid AND nPDCamt=@expectedPDC AND nEVAT=@expectedVAT) RAISERROR('Staging subsidiary update mismatch.',16,1);
ROLLBACK;
IF NOT EXISTS(SELECT 1 FROM dbo.tSIHed_EDI WHERE cSINo=@LegacySI AND ISNULL(nPaidAmt,0)=@paid AND ISNULL(nPDCamt,0)=@pdc AND ISNULL(nEVAT,0)=@vat) RAISERROR('Rollback verification failed.',16,1);
SELECT @LegacySI AS LegacySI,@source AS SourceSI,@expectedPaid AS TestPaid,@expectedPDC AS TestPDC,@expectedVAT AS TestCWT,'PASS_ROLLBACK' AS Result;
END TRY BEGIN CATCH IF XACT_STATE()<>0 ROLLBACK; SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err); END CATCH;
END
