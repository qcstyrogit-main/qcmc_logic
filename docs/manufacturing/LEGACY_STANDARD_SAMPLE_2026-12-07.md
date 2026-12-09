# Legacy production-standard sample import — 2026-12-07

**Site:** `erp.qcstyro.local` (local development ERPNext). **Source:** read-only `MRP.dbo.M_ProdStandard`, `M_ProdStandard_RPP`, `T_JOFG`. **Result:** 20 new BOM drafts, 10 QC and 10 MC. These are inactive and nondefault (`docstatus=0`, `is_active=0`, `is_default=0`). The existing submitted default BOMs and Items were not changed. No Work Order, Job Card, Stock Entry, stock ledger, accounting or payroll record was created or modified. `CUTTING` Operation and Workstation Type masters were added because two QC drafts contain a cutting stage.

The latest Job Order per selected company/item/process (through 2026-12-07) supplied SOPH and a machine key. A production-standard row was accepted only when company, item, process and machine matched exactly. Its cavity, standard weight, standard pack, reject/stabilizer and density values populated available BOM fields where positive. Rate per minute was derived from the Job Order SOPH and standard cavity count to keep the installed BOM fields internally consistent. The submitted default BOM supplied existing material rows; the draft's raw-material operation allocations and semi-finished tracking were cleared for review. The exact-machine RPP `CUT` and `PACK` positions added operation steps and their SOPH. RPP rows for other machines were treated as alternatives. A missing exact-machine RPP position did not become a new step. Main process names/types are migration interpretations and need production-owner review before any draft is submitted or made default.

| Company | Item | Process | Recent legacy JO | Machine | New draft BOM | Proposed operations | RPP CUT/PACK SOPH | Source default BOM |
|---|---|---|---|---|---|---|---|---|
| QC | `EIXBB` | `EPSBX` | `26ES001799` | `BXM2` | `BOM-EIXBB-005` | INJECTION → PACKING | pack_soph 80 | `BOM-EIXBB-003` |
| QC | `EIEBDPB01M` | `ERB` | `26ES001800` | `KUR11` | `BOM-EIEBDPB01M-002` | INJECTION → PACKING | pack_soph 190 | `BOM-EIEBDPB01M-001` |
| QC | `EFC8CPTS` | `TW` | `26TW001486` | `TW-1` | `BOM-EFC8CPTS-002` | TW | none exact-machine | `BOM-EFC8CPTS-001` |
| QC | `PFXC1100` | `VFK` | `26FP001381` | `VFK2` | `BOM-PFXC1100-004` | FORMING | none exact-machine | `BOM-PFXC1100-003` |
| QC | `PELBPTC1` | `TFSTA` | `26FP001387` | `TF1` | `BOM-PELBPTC1-003` | FORMING → CUTTING → PACKING | cut_soph 1084, pack_soph 2751 | `BOM-PELBPTC1-002` |
| QC | `PETPT13MN` | `TFRIG` | `26CP001318` | `TF4` | `BOM-PETPT13MN-003` | FORMING | none exact-machine | `BOM-PETPT13MN-002` |
| QC | `VFP8SM25` | `PP` | `26FP001384` | `PFM2` | `BOM-VFP8SM25-003` | FORMING | none exact-machine | `BOM-VFP8SM25-002` |
| QC | `VEU22S` | `PET35` | `26CP001321` | `PET2` | `BOM-VEU22S-003` | FORMING → PACKING | pack_soph 2095 | `BOM-VEU22S-001` |
| QC | `PFXC1L161` | `PRINT` | `26-3300476` | `PRN01` | `BOM-PFXC1L161-002` | PRINTING → PACKING | pack_soph 1805 | `BOM-PFXC1L161-001` |
| QC | `PFTT510` | `AVM` | `26FP001376` | `AVM2` | `BOM-PFTT510-004` | FORMING → CUTTING → PACKING | cut_soph 1911, pack_soph 903 | `BOM-PFTT510-003` |
| MC | `VEU14B1631` | `CUPRT` | `CP2612-010` | `PRT4` | `BOM-VEU14B1631-002` | PRINTING | none exact-machine | `BOM-VEU14B1631-001` |
| MC | `VFP10C2413` | `CUPRT` | `CP2612-007` | `PRT1` | `BOM-VFP10C2413-002` | PRINTING | none exact-machine | `BOM-VFP10C2413-001` |
| MC | `VFS16W0271` | `CUPRT` | `CP2612-006` | `PRT2` | `BOM-VFS16W0271-002` | PRINTING | none exact-machine | `BOM-VFS16W0271-001` |
| MC | `VFP12F128` | `CUPRT` | `CP2612-005` | `PRT4` | `BOM-VFP12F128-002` | PRINTING | none exact-machine | `BOM-VFP12F128-001` |
| MC | `VFT12S1602` | `ETPRT` | `ET2612-015` | `PRT7` | `BOM-VFT12S1602-003` | PRINTING → PACKING | pack_soph 1286 | `BOM-VFT12S1602-002` |
| MC | `VFT12P0984` | `ETPRT` | `ET2612-014` | `PRT5` | `BOM-VFT12P0984-002` | PRINTING | none exact-machine | `BOM-VFT12P0984-001` |
| MC | `VFT12ME641` | `ETPRT` | `ET2612-011` | `PRT5` | `BOM-VFT12ME641-002` | PRINTING | none exact-machine | `BOM-VFT12ME641-001` |
| MC | `VFT12P159` | `ETPRT` | `ET2612-013` | `PRT5` | `BOM-VFT12P159-002` | PRINTING | none exact-machine | `BOM-VFT12P159-001` |
| MC | `VFA1JOL` | `TFMC` | `T2612-023` | `TF19` | `BOM-VFA1JOL-004` | FORMING | none exact-machine | `BOM-VFA1JOL-003` |
| MC | `VFL.75100` | `TFMC` | `T2611-108` | `TF23` | `BOM-VFL.75100-017` | FORMING | none exact-machine | `BOM-VFL.75100-016` |

## Verification and limits

- A rollback-only ORM insert rehearsal passed for all 20; the committed batch then passed the same insert path.
- Post-commit SQL inspection found exactly 20 drafts with flags `(0,0,0)`, 29 operation rows and seven multi-operation BOMs. All 20 source submitted default BOMs still exist. `CUTTING` Operation and Workstation Type exist.
- The drafts are review artifacts. Their copied material quantities, process mapping, operation times, workstation types, valuation and semi-finished allocation require production/engineering approval. Main operation time uses BOM quantity divided by latest Job Order SOPH; stage time uses exact-machine RPP SOPH. Machines absent from the ERPNext Workstation master were not linked in `custom_machine` or main operation workstation.
- Legacy tables contain multiple standard rows and machine variants. The newest `dModdate` among exact-machine rows was used where there were several; source status and approved effective dates were not independently established. No historical SOPH snapshot was added to active production records.
- MC sample spans CUPRT, ETPRT and TFMC; the selected recent MC Items with existing default BOMs did not give wider validated process coverage. Additional MC INJ, REPCK and SW items need material/BOM mapping before import.
- `CUTTING` master existence does not imply a cutting Workstation is configured. Final operation and semi-finished material assignments remain open.

## 2026-12-07 roll-material correction

The first sample import copied material rows from the existing default BOM, which omitted the `M_ProdStandard.cRollCode` material on six QC drafts and retained a different roll on one MC draft. A source-to-draft review found eight selected standards with nonempty `cRollCode`. After a rollback-only ORM rehearsal, the eight inactive drafts were saved through the existing BOM lifecycle hook. Each now has exactly one `Rolls` Item row with the exact source code:

| Company | Finished item | Draft BOM | Source roll code now in BOM Item | Calculated roll KG | Yield used |
|---|---|---|---|---:|---:|
| QC | PFXC1100 | BOM-PFXC1100-004 | WPO2343WC6 | 2.192 | 1.00 provisional |
| QC | PELBPTC1 | BOM-PELBPTC1-003 | WLT25650F2 | 3.193 | 1.00 provisional |
| QC | PETPT13MN | BOM-PETPT13MN-003 | WLT23650 | 1.410 | 1.00 provisional |
| QC | VFP8SM25 | BOM-VFP8SM25-003 | WLP88640F1 | 2.300 | 1.00 provisional |
| QC | VEU22S | BOM-VEU22S-003 | WLT135650 | 13.144 | 1.00 provisional |
| QC | PFTT510 | BOM-PFTT510-004 | WPO2525W | 3.090 | 1.00 provisional |
| MC | VFA1JOL | BOM-VFA1JOL-004 | WLS34700W2 | 3.109 | 0.39 copied |
| MC | VFL.75100 | BOM-VFL.75100-017 | WLS24475 | 2.044 | 0.40 copied |

`WPO2343WC6` was absent from ERPNext and was created as a `Rolls`/KG Item with the existing nearby WPO23 inventory classification; its descriptive/master attributes remain to be verified. `VFA1JOL` already had the correct roll. `VFL.75100` had `WLS24690F1` in the copied draft; that roll row was replaced with `WLS24475`. The submitted default BOMs were not changed.

### Existing BOM calculation reviewed

`hooks.py` runs `customs/bom_numeric_fields.py`, `customs/bom_soph.py`, `customs/bom_roll_required_kg.py`, component-rate fetch, and roll-formulation rules on BOM `before_validate`. The roll-required hook recognizes rows whose Item Group is exactly `Rolls`, allows one such row, and computes:

`round(((BOM quantity × standard weight grams / 1000) / roll yield) × (1 + (stabilizer % + reject %) / 100), 3)` KG.

It sets both BOM Item `qty` and `custom_roll_required_kg`. If roll yield is blank/zero, the server hook sets it to `1`. The Desk `public/js/bom.js` applies the same formula but asks for a missing yield. The six QC drafts had no reviewed yield, so the server saved `1`; their roll quantities are **provisional**, not approved consumption standards. The source `nRollWtKgPerPiece` was not substituted for yield because no verified mapping establishes those fields as equivalent. Review yield, raw material rates/valuation, and roll master details before submitting any draft.

`customs/bom_soph.py` sets SOPH = cavity × rate/minute × 60. It sets each operation time to BOM quantity × 60 / SOPH; `PACKING` uses `custom_pack_soph` when set. The installed server/Desk calculation does **not** use `custom_cutter_soph` for `CUTTING` operation time. The draft CUTTING times therefore use the main SOPH on save despite the recorded cutter rate. This is a separate calculation gap to resolve before activating those drafts.

Post-save read-only inspection verified eight exact roll codes, matching `qty` and `custom_roll_required_kg`, and `docstatus=0/is_active=0/is_default=0` on all eight BOMs.
