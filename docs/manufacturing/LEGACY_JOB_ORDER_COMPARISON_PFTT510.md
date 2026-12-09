# Legacy PFTT510 Job Order versus ERPNext Work Order

Verified 2026-12-07 on local `erp.qcstyro.local`, source revision `706fd63`. Legacy source was read-only `MRP.dbo.T_JOFG` Job Order `26FP001376`; ERPNext comparison record is **draft** `MFG-WO-2026-00025`, created with standard ERPNext `make_work_order` from submitted/default `BOM-PFTT510-004`. The draft was not submitted. It has no Job Cards, Stock Entries, inventory postings or accounting entries.

| Measure | Legacy `26FP001376` | ERPNext draft `MFG-WO-2026-00025` | Assessment |
|---|---:|---:|---|
| Company / Item | QC / PFTT510 | QC Styropackaging / PFTT510 | Match |
| Job/Planned start date | 2026-12-07 | 2026-12-07 00:00 | Date matched; legacy time not specified |
| Due date | 2026-12-20 | 2026-12-20 | Match |
| Sales Order | None; reference type TIL | None | Match for comparison |
| Production quantity | 40,000 | 40,000 | Match |
| Main process/machine | AVM / AVM2 | FORMING / AVM2 | Process mapping, machine match |
| SOPH | 3,684 | 3,684 on BOM | Match |
| Cavities | 8 | 8 on BOM | Match |
| Standard weight | 7.5 g | 7.5 g on BOM | Match |
| Standard pack | 10 | 10 on BOM | Match |
| Roll code | WPO2525W | WPO2525W required Item | Match |
| Roll required | **441.4271 kg** | **309.000 kg** | **Short by 132.4271 kg (30.0% of legacy)** |
| Roll yield input | `nRollWtKgPerPiece` 0.7000 | `custom_roll_yield` 1.0000 | Different inputs; equivalence suggested by arithmetic, not approved mapping |
| Roll reject % | 2.50 | BOM reject % 2.00 plus stabilizer 1.00 | Different fields; source JO also has nRejectPcnt 2.00 and nStabPcnt 1.00 |
| Forming planned minutes | No direct JO field | 651.5 | 40,000 × 60 / 3,684, rounded by BOM |
| Cutting planned minutes | RPP CUT SOPH 1,911 | 651.5 | Current BOM hook uses main SOPH; 1,911 would imply about 1,255.9 min |
| Packing planned minutes | RPP PACK SOPH 903 | 2,657.8 | Consistent with 40,000 × 60 / 903 |
| Planned operation cost | Not compared | 0 | AVM2/hour rates are 0; accounting parity unverified |

The ERPNext Work Order has required Items `FGT2` 1 RLS, `FLP102301` 1 PC, `FPLT510` 1 PC, `FPP22B4801` 400 PC, `FPP36B5601` 100 PC, and `WPO2525W` 309 KG. Only the roll required quantity is compared to a matching legacy required-material field; the other five legacy component quantities were not sourced in this audit.

## Calculation diagnosis

The installed BOM hook calculates roll KG as `round(((BOM quantity × standard weight grams / 1000) / roll yield) × (1 + (stabilizer % + reject %) / 100), 3)`. With submitted BOM `custom_roll_yield=1`, 40,000 × 7.5 g and 1%+2%, this gives 309 kg. If yield were 0.7, the same calculation would give 441.429 kg, about 0.0019 kg above the legacy stored 441.4271 kg. This is strong evidence that the legacy 0.7000 field is related to yield for this Job Order, but the exact legacy rounding/source formula was not verified. Do not silently change the submitted BOM or production records based only on this inference.

`customs/bom_soph.py` applies the main SOPH to every non-PACK operation; it does not use `custom_cutter_soph`. Thus the Work Order's CUTTING time duplicates FORMING time, although the submitted BOM stores cutter SOPH 1,911. The Work Order has no WIP or FG warehouse selected and remains a comparison draft. Before production use, approve the yield mapping, correct BOM/operation calculations through the appropriate controlled BOM revision, validate source roll valuation (currently zero), assign warehouses and workstation coverage, then create a fresh Work Order and compare again.
