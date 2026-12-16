/* QCMC EDI turnover: SQL Server 2008-compatible.
   Creates only a disabled preview job and disabled schedule.
   Execute in SSMS using an authorized SQL Agent administrator.
   Do not enable or convert steps to posting until release approval,
   queue acceptance, explicit cutover/checkpoint, and non-exempt owner.
   Existing jobs and financial tables are not changed. */
USE msdb;
GO
SET NOCOUNT ON;
SET XACT_ABORT ON;
IF EXISTS (SELECT 1 FROM dbo.sysjobs WHERE name=N'QCMC_EDI_TRANSACTION_SYNC')
BEGIN
    SELECT name,enabled,SUSER_SNAME(owner_sid) AS JobOwner FROM dbo.sysjobs WHERE name=N'QCMC_EDI_TRANSACTION_SYNC';
    RAISERROR('Job already exists; review existing configuration instead of replacing it.',16,1);
    RETURN;
END;
IF EXISTS (SELECT 1 FROM dbo.sysschedules WHERE name=N'QCMC_EDI_5MIN_DISABLED')
BEGIN RAISERROR('Schedule already exists; review it first.',16,1); RETURN; END;
DECLARE @job uniqueidentifier,@schedule int,@rc int,@err nvarchar(2048);
DECLARE @owner sysname;
SET @owner=N'QCEDSA0'+NCHAR(92)+N'Administrator';
IF ISNULL(IS_SRVROLEMEMBER('sysadmin',@owner),0)<>1
BEGIN RAISERROR('Expected job owner is not sysadmin.',16,1); RETURN; END;
BEGIN TRY
BEGIN TRAN;
EXEC @rc=dbo.sp_add_job @job_name=N'QCMC_EDI_TRANSACTION_SYNC',@enabled=0,
 @description=N'Disabled EDI turnover job; preview only until explicit production release.',
 @owner_login_name=@owner,@job_id=@job OUTPUT;
IF @rc<>0 RAISERROR('sp_add_job failed.',16,1);
EXEC @rc=dbo.sp_add_jobstep @job_id=@job,@step_id=1,@step_name=N'QC - preview intake and queue',
 @subsystem=N'TSQL',@database_name=N'ARIS',
 @command=N'SET NOCOUNT ON;
IF ORIGINAL_LOGIN()<>N''NT AUTHORITY''+NCHAR(92)+N''SYSTEM'' OR SYSTEM_USER<>N''NT AUTHORITY''+NCHAR(92)+N''SYSTEM'' OR ISNULL(IS_SRVROLEMEMBER(''sysadmin''),0)<>1
BEGIN RAISERROR(''Unexpected SQL Agent execution context'',16,1); RETURN; END;
DECLARE @To datetime,@From datetime;
SET @To=CONVERT(datetime,CONVERT(varchar(19),DATEADD(minute,-5,GETDATE()),120),120);
SET @From=DATEADD(minute,-5,@To);
EXEC dbo.sp_EDI_EG_LiveQueueIntake @FromModified=@From,@ToModified=@To,@MaxPerType=200,@Persist=0;
EXEC dbo.sp_EDI_EG_RunLiveQueue @MaxDispatch=20,@Post=0;',
 @on_success_action=3,@on_fail_action=2;
IF @rc<>0 RAISERROR('QC job step failed.',16,1);
EXEC @rc=dbo.sp_add_jobstep @job_id=@job,@step_id=2,@step_name=N'MC - preview intake and queue',
 @subsystem=N'TSQL',@database_name=N'ARISMC',
 @command=N'SET NOCOUNT ON;
IF ORIGINAL_LOGIN()<>N''NT AUTHORITY''+NCHAR(92)+N''SYSTEM'' OR SYSTEM_USER<>N''NT AUTHORITY''+NCHAR(92)+N''SYSTEM'' OR ISNULL(IS_SRVROLEMEMBER(''sysadmin''),0)<>1
BEGIN RAISERROR(''Unexpected SQL Agent execution context'',16,1); RETURN; END;
DECLARE @To datetime,@From datetime;
SET @To=CONVERT(datetime,CONVERT(varchar(19),DATEADD(minute,-5,GETDATE()),120),120);
SET @From=DATEADD(minute,-5,@To);
EXEC dbo.sp_EDI_EG_LiveQueueIntake @FromModified=@From,@ToModified=@To,@MaxPerType=200,@Persist=0;
EXEC dbo.sp_EDI_EG_RunLiveQueue @MaxDispatch=20,@Post=0;',
 @on_success_action=3,@on_fail_action=2;
IF @rc<>0 RAISERROR('MC job step failed.',16,1);
EXEC @rc=dbo.sp_add_jobstep @job_id=@job,@step_id=3,@step_name=N'Preview job completion - review QC and MC history',
 @subsystem=N'TSQL',@database_name=N'msdb',
 @command=N'SELECT ''PREVIEW_ONLY: inspect both company step results; no posting or checkpoint advancement.'' AS EDIStatus;',
 @on_success_action=1,@on_fail_action=2;
IF @rc<>0 RAISERROR('Completion step failed.',16,1);
EXEC @rc=dbo.sp_add_jobschedule @job_id=@job,@name=N'QCMC_EDI_5MIN_DISABLED',@enabled=0,
 @freq_type=4,@freq_interval=1,@freq_subday_type=4,@freq_subday_interval=5,
 @active_start_date=20261211,@active_start_time=0,@schedule_id=@schedule OUTPUT;
IF @rc<>0 RAISERROR('Schedule creation failed.',16,1);
EXEC @rc=dbo.sp_add_jobserver @job_id=@job,@server_name=N'(LOCAL)';
IF @rc<>0 RAISERROR('Job server assignment failed.',16,1);
IF NOT EXISTS(SELECT 1 FROM dbo.sysjobs WHERE job_id=@job AND enabled=0)
 OR NOT EXISTS(SELECT 1 FROM dbo.sysschedules WHERE schedule_id=@schedule AND enabled=0)
 RAISERROR('Disabled status verification failed.',16,1);
COMMIT;
SELECT name,enabled,SUSER_SNAME(owner_sid) AS JobOwner FROM dbo.sysjobs WHERE job_id=@job;
SELECT name,enabled,freq_subday_interval FROM dbo.sysschedules WHERE schedule_id=@schedule;
END TRY
BEGIN CATCH
 IF XACT_STATE()<>0 ROLLBACK;
 SET @err=ERROR_MESSAGE(); RAISERROR('%s',16,1,@err);
END CATCH;
GO
/* Production conversion is a separate release step:
 - Approve non-exempt job owner and linked server access.
 - Approve cutover; initialize queue checkpoint from explicit start.
 - Verify existing OR/SR/CM/DM dispatch paths and change-event intake during R02.
 - Verify queue persistence, retries and failure reporting.
 - Replace preview steps with checkpoint-driven intake and posting calls.
 - Retain native writer settings and trigger guards.
 - Enable job and schedule only after authorization.
*/