CREATE PROCEDURE dbo.sp_EDI_EG_LiveRetryReview
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @MaxRows int=200 AS
BEGIN
SET NOCOUNT ON;
IF DB_NAME()<>'ARISMC' OR @MaxRows IS NULL OR @MaxRows NOT BETWEEN 1 AND 1000 BEGIN RAISERROR('Invalid retry report limit.',16,1); RETURN; END;
;WITH latest AS (
 SELECT IntegrationName,DocumentNo,MAX(LogID) LastDispatchID
 FROM dbo.tEDITransactionLog
 WHERE RIGHT(IntegrationName,5)='_LIVE' AND Action='DISPATCH' AND DocumentNo IS NOT NULL
 GROUP BY IntegrationName,DocumentNo
), attempts AS (
 SELECT l.IntegrationName,l.DocumentNo,l.LastDispatchID,d.LogDate LastAttemptDate,d.Status LastDispatchResult,d.Message LastMessage,
 (SELECT COUNT(*) FROM dbo.tEDITransactionLog e WHERE e.IntegrationName=l.IntegrationName AND e.DocumentNo=l.DocumentNo AND e.Action='DISPATCH' AND e.Status IN ('WRITER_ERROR','TRACE_REVIEW') AND e.LogID>ISNULL((SELECT MAX(p.LogID) FROM dbo.tEDITransactionLog p WHERE p.IntegrationName=l.IntegrationName AND p.DocumentNo=l.DocumentNo AND p.Action='DISPATCH' AND p.Status='WRITER_RETURNED'),0)) FailedAttemptsSinceWriterReturn,
 t.Status TrackingStatus,t.LastAction,t.LastSyncDate
 FROM latest l JOIN dbo.tEDITransactionLog d ON d.LogID=l.LastDispatchID
 LEFT JOIN dbo.tEDITransaction t ON t.IntegrationName=l.IntegrationName AND t.DocumentNo=l.DocumentNo
)
SELECT TOP (@MaxRows) *,CASE WHEN LastDispatchResult='WRITER_ERROR' THEN 'RETRY_OR_REVIEW' ELSE 'TRACE_REVIEW' END ReviewAction
FROM attempts WHERE LastDispatchResult IN ('WRITER_ERROR','TRACE_REVIEW')
ORDER BY LastAttemptDate,IntegrationName,DocumentNo;
SELECT 'READ_ONLY_RETRY_REVIEW' EDIAction,0 CheckpointAdvanced;
END
