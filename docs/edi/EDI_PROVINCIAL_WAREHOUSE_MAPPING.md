# Approved provincial FG warehouse mapping — 2026-12-10
User confirmed branch codes; QCMC tabWarehouse and ARIS/ARISMC dbo.mWhouse verified read-only. All ten codes ACTIVE, LprovWH=Y in both; LdefaultWH=N in ARIS, Y in ARISMC. All 14 source names below are enabled leaf warehouses.

| Branch | Legacy code | QC source | MC source |
|---|---|---|---|
| Laguna | CALAB | FG - Laguna - QC | FG - Laguna - MC |
| CDO | CDO | — | FG - CDO - MC |
| Davao | DAVAO | — | FG - Davao - MC |
| Iloilo | ILOIL | — | FG - Iloilo - MC |
| La Union | LAUNI | FG - La Union - QC | FG - La Union - MC |
| Pampanga | PAMPA | FG - Pampanga - QC | FG - Pampanga - MC |
| Bacolod | BACOL | — | FG - Bacolod - MC |
| Quezon | QUEZO | FG - Quezon - QC | FG - Quezon - MC |
| Cebu | CEBU | — | FG - Cebu - MC |
| Zamboanga | ZAMBO | — | FG - Zamboanga - MC |

Use exact FG source name and company for provincial destination routing. Validate against active mWhouse. Preserve existing head-office SO issuing/default warehouse and location until native provincial SO/WT/DR evidence establishes their relationship; do not blindly set SO DefaultWhouse to delivery warehouse. Physical returns retain separately approved hold/grade routing. Existing tEDISettings posting gates remain disabled. Note actual QC FG name is FG - Sta Clara (no period), while older SQL contains FG - Sta. Clara. Do not treat unrelated FG warehouses as provincial. No live records changed. Apply mapping to DR/SI/OR/CM/original-SR/cancellation and queue intake, then test previews and dependency acceptance. SO/WT semantics require evidence.
## QCALA exception — Dec 10
User confirmed QCALA is also ERPNext Laguna. ARIS 2026 noncancelled invoices: EPE 417, MPINC 355, DMBRO 238, DMIPE 9, MPIPE 6; no ARISMC QCALA invoices in same period. All five customer master warehouse values QCEDS, so cannot use MCustomer.cWhouse alone. Conditional QC resolver rule: FG - Laguna - QC plus one of these five legacy customer codes -> QCALA; other Laguna QC -> CALAB; non-Laguna unchanged. Additional three codes inferred from historical evidence, subject to user review. Resolver and six callers deployed; SO default GUYON/H unchanged. SystemData CALAB absent in ARIS, QCALA exists; do not substitute QCALA solely to pass period validation. Native DR triggers refer to DCLOSEINVTYPERIOD; actual SystemData column query failed, schema/trigger context needs resolution. Positive QCALA source preview pending. No financial DML.
