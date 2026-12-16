# Legacy BOM migration mapping — PFTT510 pilot
Verified 2026-12-07 via read-only MRP SQL and ERPNext development API. User requested pilot correction and reusable migration instructions; do not bulk modify the other 19 samples without authorization.

## Source and selection
Use MRP.dbo.M_ProdStandard (header), M_ProdStandard_BOM (materials), M_ProdStandard_RPP (operation rates), M_Machine (machine group). Join company/product/process/cavities/machine. SP_REQMaterials selects MC exact machine, QC SAMPLE exact machine, QC ACTIVE within machine group, ACTIVE/SAMPLE only, DISTINCT material standard rows. SP_checkReqBOM uses exact machine for initial rebuild; investigate conflicting group standards rather than silently merging. Use T_JOFG and T_JOFGStdMat as transaction acceptance evidence, not master-data source. Do not copy existing ERPNext material rows as authoritative. Never execute legacy write procedures for comparison.

## Header mapping
- cCompanycode -> company; cProdCode -> item; cProcessCode -> operation mapping (review); cMachCode -> custom_machine; nCavs -> custom_number_of_cavity.
- nStdWt -> custom_standard_weight_grams; nRollWtKgPerPiece -> custom_roll_yield (verified for PFTT510, validate other process families); nStabPcnt -> custom_stabilizer_percent; nRejPcnt -> custom_reject_percent. Do not substitute nRollRejectPercent for production reject.
- nStdPackQty -> custom_standard_pack; nStdPackQtyBigPck -> separate big-pack basis (verify available fields; BOM quantity is not semantically the same field).
- cRollCode -> exact Rolls item in KG. Preserve nRollStdWt and nRollRejectPercent as source metadata, not extra multipliers.
- SOPH and cavity/rate per minute must agree; RPP CUT -> custom_cutter_soph, PACK -> custom_pack_soph. Review process and machine variants.
- cItemTag and nQty from M_ProdStandard_BOM must retain original basis and precision, with nUnit mapped to stock UOM/conversion (PCS -> PC; GMS -> KG where legacy procedure specifies).

## Exact order-level rules
Roll KG = ROUND_HALF_UP(order_qty * standard_weight_g / 1000 / yield, 2) * (1 + (stabilizer_pct + production_reject_pct)/100). Matches all 15 PFTT510 historical records tested exactly. Do not round BOM then multiply for parity; compute from actual WO qty. Missing/zero yield must be flagged, not silently treated as 1. Broader QC/MC process validation pending.
SP = order_qty / small_pack * standard_material_qty; BP = order_qty / big_pack * standard_material_qty; NA = order_qty * standard_material_qty / 1000; other = order_qty * standard_material_qty. SP_REQMaterials casts intermediate to decimal(13,4), then rounds to whole units; FGT prefix with SP/BP uses ceiling after intermediate cast. Preserve fractional BOM ratios; apply final rounding at WO level. Do not blindly generalize to other procedures without validation.
Operation minutes = order_qty * 60 / applicable operation SOPH. Current bom_soph.py ignores cutter SOPH; current bom_roll_required_kg.py rounds to 3 decimals at BOM and defaults yield to 1. These are outstanding backend gaps; client parity and Job Card/MR/Stock Entry propagation also require tests.

## Pilot QC PFTT510 / AVM / AVM2 / 8 cavities
Legacy JO 26FP001376, qty 40000, small pack 10, big pack 400, weight 7.5g, yield .7, stabilizer 1%, reject 2%, roll WPO2525W, roll standard weight 25.50, roll reject 2.50. SOPH forming 3684, cutting 1911, packing 903.
| Item | Tag | Source nQty | BOM qty at 400 (unrounded packaging ratio) | Expected WO at 40000 |
|---|---|---:|---:|---:|
| FGT2 | BP | .0114 | .0114 | 2 RLS |
| FLP102301 | SP | 1 | 40 | 4000 PC |
| FPLT510 | SP | 1 | 40 | 4000 PC |
| FPP22B4801 | BP | 4 | 4 | 400 PC |
| FPP36B5601 | BP | 1 | 1 | 100 PC |
| WPO2525W | roll | calculated | 4.4187 | 441.4271 KG |
Expected operation minutes 651.4658 / 1255.8870 / 2657.8073 (approx).
Existing submitted BOM-PFTT510-004 and draft MFG-WO-2026-00025 originally had 309 KG and packaging 1/1/1/400/100. Preserve original submitted BOM; use nondefault draft revision for review. Do not submit/activate until calculations and valuation are verified. Other 19 sample BOMs unchanged.
## Next uploads
Use same 10 QC/10 MC sample references in LEGACY_STANDARD_SAMPLE_2026-12-07.md. Recover or create reusable idempotent migration utility. Dry-run source/target comparison, explicitly report unmatched/ambiguous standards, missing fields/masters/UOM, and discrepancies. Reconcile existing samples before creating duplicates; never silently activate or overwrite submitted BOMs. Validate historical JO quantities and material rows per company/process. Record actual saved values and acceptance evidence. No live legacy writes.
## Execution status — 2026-12-07
ChatGPT Bridge BOM draft creation attempted with the verified mapping, but write access rejected BOM as not allowlisted or sensitive. No BOM or WO change confirmed. Use authorized Codex development access to create a nondefault corrected draft revision; verify saved rows and then implement remaining backend parity rules. Do not bypass the Bridge permission boundary.
## Playwright pilot result — 2026-12-07
Standard Desk Actions > New Version succeeded. BOM-PFTT510-005 saved draft, inactive, nondefault; original -004 remains submitted active default. Saved yield 0.7, base quantity 400. Saved items: FGT2=0.01, FLP102301=40, FPLT510=40, FPP22B4801=4, FPP36B5601=1, WPO2525W=4.414. Saved operation minutes: FORMING=6.515, CUTTING=6.515, PACKING=26.578. Remaining precision and order-level rounding and cutting SOPH backend gaps must be fixed before submission. WO25 unchanged.
## Work Order acceptance — 2026-12-07
User submitted BOM-PFTT510-005 (active/default). Created MFG-WO-2026-00026 via standard Desk BOM > Create > Job Order, quantity 40000, single-level BOM, draft. API verified saved FGT2=1 RLS, FLP102301=4000 PC, FPLT510=4000 PC, FPP22B4801=400 PC, FPP36B5601=100 PC, WPO2525W=441.4 KG. Legacy differences: FGT2 short 1, roll short .0271 KG; Cutting remains 651.5 min versus expected 1255.89. Forming 651.5, Packing 2657.8. Warehouse defaults selected from Guyong precedent and AVM2 CPS plant floor (RMFS - Guyong): source RMFS - Guyong, WIP WIP - Guyong, FG FG - Guyong. Due 2026-12-20; planned start saved 2026-12-06 21:30:00 despite attempted Dec 7 midnight, browser date conversion issue pending. WO25 preserved. No submission or stock posting. Backend parity incomplete; do not use as accepted production standard yet.

## 2026-12-15 — PFTT510 surgical implementation and migration contract
Scope: FG standard -> native BOM -> draft Work Order; preserve existing Roll BOM formulation, unrelated manufacturing flows, legacy data and submitted BOMs. Source changes only, runtime acceptance pending.

1. Select the exact verified company/product/process/cavity/machine source. Use the source standard, not existing ERPNext material quantities or historical Job Order quantities, as master-data authority. Record exceptions for review. PFTT510 QC/AVM/8/AVM2 is a comparison case; its base BOM quantity, yield, material standards and SOPH values still require engineering approval before a new BOM revision is accepted.
2. Interpret legacy BP (Big Pack), SP (Standard Pack) and PP (Per Piece) classifications in the future migration script. Normalize each source quantity into native ERPNext BOM Item quantities and UOM conversions using the verified source standard. Do not add custom encoding requirements or infer a classification from an existing ERPNext BOM quantity.
3. Keep roll KG, formulation and Work Order calculations on their existing paths and fields. Do not replace or round engineering consumption to whole rolls. Validate the native BOM and Work Order results against the approved source standard before activation.
4. Packing tape engineering standards are in inches. Preserve fractional consumption through the existing BOM quantity fields and verified item UOM conversions, including conversion to stock UOM where appropriate.
5. Rejected custom fields and their calculation module were removed. Do not add replacement fields, calculation hooks, or alternate encoding requirements.
6. Preserve six-decimal precision for BOM Item.qty, BOM Item.stock_qty and Work Order Item.required_qty. Preserve the cutting SOPH correction in server and Desk code, and all existing roll KG computations.
7. Future migration acceptance must verify exact source selection, native material quantities, UOM conversions, operations and Work Order results on a reviewed draft. Preserve existing submitted BOMs and Work Orders; do not activate or submit a migrated BOM or Work Order without the applicable approval.

Status: rejected Custom Field records removed from development site `erp.qcstyro.local` using the Frappe ORM. Both fields are absent from runtime BOM Item metadata and `fixtures/custom_field.json`; no hook or fixture migration recreates them. BOM and Work Order fingerprints remained unchanged. Native migration implementation and fresh BOM/Work Order acceptance remain future work.

## 2026-12-15 — User-approved revision (cleanup completed)
Rejected `BOM Item-custom_legacy_fg_calc` and `BOM Item-custom_legacy_fg_basis_qty`. Their Custom Field records were deleted from development site `erp.qcstyro.local` through the Frappe ORM; runtime BOM Item metadata confirms both fields are absent. Both are absent from `fixtures/custom_field.json`, and `hooks.py` has no reference to the abandoned calculation module. The implementation and its isolated test were removed. Cache was cleared for BOM Item and BOM metadata. BOM and Work Order name/docstatus/modified fingerprints were unchanged (5,046 BOMs and 27 Work Orders).

Preserve six-decimal precision for BOM Item qty/stock_qty and Work Order Item required_qty, the cutting SOPH correction in Python and JavaScript, and all existing roll KG, formulation and Work Order computations. A future migration script must interpret BP (Big Pack), SP (Standard Pack) and PP (Per Piece) classifications and populate native ERPNext BOM quantities. Packing tape engineering standards are in inches; preserve fractional consumption through existing quantity fields and verified UOM conversions. Do not add replacement fields, calculation hooks or additional encoding requirements. Existing submitted BOMs and Work Orders remain unchanged. Native migration and fresh BOM/Work Order acceptance are still pending; no production deployment was performed.
