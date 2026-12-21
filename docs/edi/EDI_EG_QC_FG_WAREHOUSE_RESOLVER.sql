CREATE PROCEDURE dbo.sp_EDI_EG_ResolveFGWarehouse
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @SourceWarehouse varchar(140),@LegacyWarehouse varchar(5) OUTPUT,@LegacyCustomer varchar(5)=NULL AS
BEGIN
SET NOCOUNT ON;
SET @LegacyWarehouse=CASE @SourceWarehouse WHEN 'FG - EDSA' THEN 'QCEDS' WHEN 'FG - Guyong' THEN 'GUYON' WHEN 'FG - Sta Clara' THEN 'STCLA' WHEN 'FG - Laguna - QC' THEN 'CALAB' WHEN 'FG - La Union - QC' THEN 'LAUNI' WHEN 'FG - Pampanga - QC' THEN 'PAMPA' WHEN 'FG - Quezon - QC' THEN 'QUEZO' ELSE NULL END;
IF @SourceWarehouse='FG - Laguna - QC' AND @LegacyCustomer IN ('EPE','MPINC','DMBRO','DMIPE','MPIPE') SET @LegacyWarehouse='QCALA';
IF NOT EXISTS(SELECT 1 FROM dbo.mWhouse WHERE cWhouse=@LegacyWarehouse AND cStatus='ACTIVE' AND (cWhouse NOT IN ('CALAB','CDO','DAVAO','ILOIL','LAUNI','PAMPA','BACOL','QUEZO','CEBU','ZAMBO','QCALA') OR LprovWH='Y')) SET @LegacyWarehouse=NULL;
END