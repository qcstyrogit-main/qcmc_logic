# Manufacturing current state

- **Phase:** backend hardening and standard-form acceptance; Workbench alignment follows.
- **Verification:** 2026-12-07, source and historical-document audit at ; no live database inspection or transaction execution in this audit.
- **Implemented in source:** Process Card shift/Job Card assignment and closeout; output declaration, audited correction and confirmation on native Time Logs; per-operation/downstream limits; participation DR/PCR context; linked QA, downtime and repair; shift summary; final-operation partial receipt allocation and cancellation; scanner draft handling; Work Order history. See [audit](MANUFACTURING_AUDIT.md).
- **Historically executed:** WO 00021/00022 receipt, cancellation, concurrency and transfer cases recorded in ; provenance is prior development notes, not current re-execution.
- **Gaps:** native time aggregation mixes output and labor intervals; no SOPH snapshot; no payroll integration or MCA policy; QA-reject FG eligibility and scrap policy undecided; Asset-to-Workstation master mapping absent; QC/Multiplast and plant variants unverified; role-based full-flow acceptance incomplete.
- **Blocked by evidence:** WO 00023/00024 and PO-JOB00032/PC-2026-00015 cannot be characterized from available historical records. The reported 2,000 declared/0 confirmed/3,000 transferred/1,440-minute state remains a user-supplied scenario, pending authorized read-only database verification.
- **Latest test record:** historical 2026-11-26 Node suite: 35 pass, 0 fail; Python database tests not executed. No test run in this audit.
- **Known incomplete transactions:** QA MAT-QA-2026-00001 lacked reading rows in the 2026-11-26 note; Process Card approval was unverified then. Status today unknown.
- **Next batch:** inspect scenario read-only on named development site; reproduce cost/time propagation on disposable site; decide interval model; fix aggregation and add regression; perform role-based standard-form acceptance.
- **Key sources:** , , , , , , , , Process Card controller, stock entry/scanner APIs, and .

## Next execution commands

From , first verify that the named site is an authorized disposable development/test site before running any database test. The known site directory  is **not** by itself proof of disposability.



Then use read-only document/SQL inspection on the named authorized site for WO23/24 and execute AT01–AT15 through standard forms and APIs with role-specific users. Record exact site, revision, transaction IDs, ledger/accounting effects and results here. Do not infer that the historical site is disposable.

## 2026-12-07 legacy standard sample batch

Imported 10 QC and 10 MC production-standard samples as **inactive, nondefault draft BOM revisions** on local ; seven have multiple operations. Added  Operation and Workstation Type masters. A rollback rehearsal and post-commit read-only check confirmed 20 drafts, 29 operation rows and all 20 prior submitted default BOMs intact. No Items, stock or accounting transactions were changed. See  for exact item/JO/BOM references and review limits. Next action is production-engineering review of the draft mappings, materials, rates and missing Workstation links; do not activate them from this evidence alone. The earlier current-state audit remains the baseline for backend readiness.

## 2026-12-07 roll-code follow-up

Corrected all eight sample BOM drafts whose selected  row has . Six QC roll rows were added, one MC roll row was replaced, and one MC roll row already matched. Created missing roll Item . Post-save read-only verification confirmed exact roll codes and computed KG on each inactive draft. Six QC quantities use the BOM hook's provisional yield ; production yield requires review.  is stored but is not used by the current operation-time calculation. Details and item-level quantities are in .

## 2026-12-07 PFTT510 Work Order comparison

After the user submitted , created draft  from the standard ERPNext Work Order maker to mirror legacy Job Order  (40,000 PFTT510, QC, AVM2, dated 2026-12-07, due 2026-12-20). ERPNext required 309 kg WPO2525W; legacy JO stores 441.4271 kg. The active BOM uses yield 1, while the legacy row carries 0.7000 in . A 0.7 yield would produce about 441.429 kg with the installed formula, but this equivalence and rounding remain unapproved. CUTTING planned time also uses main SOPH instead of stored cutter SOPH. See . Draft has no Job Cards or stock/accounting posting; WIP/FG warehouses are unset. Next action: approve mapping and correct the BOM/calculation before creating a new production Work Order.

## 2026-12-15 PFTT510 focused acceptance
The proposed opt-in FG fields and Work Order calculation were rejected and removed. The two Custom Field records were deleted from development site `erp.qcstyro.local` through the Frappe ORM; both fields are absent from runtime BOM Item metadata and source fixtures. The abandoned module and test file were removed, and `hooks.py` has no reference to the module. Metadata caches for BOM Item and BOM were cleared. All 5,046 BOM and 27 Work Order name/docstatus/modified fingerprints were unchanged. The three approved precision setters remain at 6; the cutting SOPH server/client correction and existing roll KG, formulation and Work Order computations are preserved. Future migration must interpret BP/SP/PP classifications and use native BOM quantity/UOM conversions. Packing tape engineering standards remain inches-based, with fractional consumption preserved through existing quantities and conversions. Native migration and fresh BOM/Work Order acceptance remain pending; no transaction changes or production deployment occurred.

## 2026-12-15 — User-approved revision (cleanup completed)
Rejected `BOM Item-custom_legacy_fg_calc` and `BOM Item-custom_legacy_fg_basis_qty` were removed from the development database and source. Frappe ORM deletion and fresh metadata checks confirmed both fields absent on `erp.qcstyro.local`; fixture and hook checks confirmed migrations/source hooks will not recreate them. The abandoned module and test were deleted. BOM Item and BOM metadata caches were cleared. BOM and Work Order fingerprints remained unchanged. Preserve the three six-decimal precision setters, cutting SOPH fix, and existing roll KG, formulation and Work Order computations. A future migration script will interpret BP/SP/PP and populate native BOM quantities. Preserve inch-based packing tape consumption through existing quantity fields and UOM conversions. No replacement fields, calculation hooks or extra encoding requirements. Native migration and fresh BOM/Work Order acceptance remain pending.
