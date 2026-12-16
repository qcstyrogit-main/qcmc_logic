CREATE PROCEDURE dbo.sp_EDI_EG_ResolveFGWarehouse
/* Developer: Eryk Guilalas | Developer ID: EG | MIS | Project: QCMC ERPNext EDI | Scope: Sales to Collection | Renamed: 2026-12-14 */
 @SourceWarehouse varchar(140),@LegacyWarehouse varchar(5) OUTPUT AS
BEGIN
SET NOCOUNT ON;
SET @LegacyWarehouse=CASE @SourceWarehouse WHEN 'FG - MC1' THEN 'MULTI' WHEN 'FG - Laguna - MC' THEN 'CALAB' WHEN 'FG - CDO - MC' THEN 'CDO' WHEN 'FG - Davao - MC' THEN 'DAVAO' WHEN 'FG - Iloilo - MC' THEN 'ILOIL' WHEN 'FG - La Union - MC' THEN 'LAUNI' WHEN 'FG - Pampanga - MC' THEN 'PAMPA' WHEN 'FG - Bacolod - MC' THEN 'BACOL' WHEN 'FG - Quezon - MC' THEN 'QUEZO' WHEN 'FG - Cebu - MC' THEN 'CEBU' WHEN 'FG - Zamboanga - MC' THEN 'ZAMBO' ELSE NULL END;
IF NOT EXISTS(SELECT 1 FROM dbo.mWhouse WHERE cWhouse=@LegacyWarehouse AND cStatus='ACTIVE' AND (cWhouse NOT IN ('CALAB','CDO','DAVAO','ILOIL','LAUNI','PAMPA','BACOL','QUEZO','CEBU','ZAMBO') OR LprovWH='Y')) SET @LegacyWarehouse=NULL;
END