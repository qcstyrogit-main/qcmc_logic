# Current FG warehouse routing — 2026-12-14
QC and MC deployed resolver rules (canonical source reviewed):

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

QC head office: FG - EDSA -> QCEDS; FG - Guyong -> GUYON; FG - Sta Clara -> STCLA. MC FG - MC1 -> MULTI; MC2 separate warehouse, not a general resolver alias. Validate active mWhouse; provincial codes require LprovWH=Y. Do not use a destination warehouse to overwrite SO issuing warehouse or location. Hold/grade routing follows EDI_DECISIONS.md. QC Laguna exception: FG - Laguna - QC plus EPE, MPINC, DMBRO, DMIPE or MPIPE -> QCALA; other customers -> CALAB. EPE/MPINC reflect user examples; additional three codes were inferred from historical transactions and are implemented, not independently user-confirmed. Do not substitute QCALA solely to pass period validation. Positive native QCALA/period acceptance remains within R02; no unrestricted native posting claimed. Provincial mappings user-confirmed; source names and exact spelling matter. Warehouse-transfer EDI remains outside scope.
