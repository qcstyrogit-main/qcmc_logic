# Manufacturing decisions

Status **Approved** below means recorded in the latest MVP as an approved architectural direction; deployment and test status are separate. **Open** requires business confirmation.

| ID | Requirement / decision | Reason and source | Implementation implication | Approval / question |
|---|---|---|---|---|
| MD01 | Standard ERPNext forms/native transactions must complete manufacturing; Workbench optional | User brief; `../manufacturing_process_card_mvp.md` | Backend hooks and form actions | Approved |
| MD02 | Process Card is one workstation/shift with explicit Job Cards | `../process_card_foundation.md` | Validate company, operation, shift overlap | Approved |
| MD03 | Declare good/rejected output on native Time Log; confirm accepted good into native completed quantity | Latest MVP | Keep declaration distinct from progress/stock posting | Approved |
| MD04 | Correct declarations through revisioned API; preserve history | Latest MVP | Block direct row edits and confirmed correction | Approved |
| MD05 | Accepted upstream good caps downstream; operation good+reject caps WO quantity | Latest MVP | Server limit checks | Approved |
| MD06 | QA intervals independent; QA rejects separate from production rejects | Latest MVP | Link QI without changing production totals | Approved |
| MD07 | Participation lives on Job Card Time Logs, separate from HRMS Attendance; DR/PCR recorded | Latest MVP | Validate employee and overlap | Approved |
| MD08 | Only submitted Manufacture Stock Entry posts FG; final Job Card intervals allocate partial receipts | Latest MVP | Lock/order, preserve/release allocations | Approved |
| MD09 | Downtime Entry drives availability; output interval union minus downtime is an actual-run proxy | Latest MVP | Label as proxy, preserve event IDs | Approved; sensor source unresolved |
| MD10 | Managers/System Managers approve Process Card after declarations confirmed and participation closed | 2026-11-26 MVP update | Closeout validation | Approved |
| MD11 | MCA approval requiredness and authoritative reference | MVP explicitly reports no rule/DocType | Define policy before enforcement | Open: who, when, source? |
| MD12 | Payroll piece-rate quantity and duplicate entitlement | No integration in audited source | Define approved basis and reversal | Open |
| MD13 | QA rejects, production rejects, scrap/process loss and FG eligibility | MVP separates quantities; receipt uses confirmed good | Define disposition/accounting | Open |
| MD14 | Machine/Asset mapping, actual run source and efficiency denominator | MVP reports no mapping or sensor | Master-data and metric policy | Open |
| MD15 | SOPH rate source and historical retention | `../process_card_workbench_task08.md` resolver; no snapshot | Decide rate/UOM and snapshot behavior | Open |
| MD16 | QC/Multiplast, Guyong/Sta. Clara/MC1/MC2 variants | User brief; no verified matrix | Map process and permissions by site | Open |
| MD17 | Whether concurrent employee participation and output should share native Time Logs for costing | ERPNext source sums all rows | Choose costing-compatible representation | Open |

## Superseded historical direction
Older Task 07/08 Workbench notes state QCMC output rows stay at `completed_qty=0` and never affect official progress; latest MVP MD03 adds explicit confirmation. Task 08 proposes a new output DocType as an alternative; the present brief prohibits creating one. Preserve those notes as history; do not implement either proposal without authorization.

## 2026-12-07 open migration decisions

| ID | Requirement / decision | Reason and source | Implementation implication | Approval / question |
|---|---|---|---|---|
| MD18 | Interpret exact-machine RPP CUT/PACK positions as sequential operations | `M_ProdStandard_RPP` has position and alternative-machine rows; sample drafts use this interpretation | Verify per process and plant before draft activation | Open; draft mapping only |
| MD19 | Use recent Job Order SOPH as sample BOM rate, with M_ProdStandard dimensions | Legacy standard rate fields differ in meaning across processes; draft mapping is documented | Confirm approved source and effective date for production standards | Open; draft mapping only |
| MD20 | Preserve or remap semi-finished material allocations in new BOMs | Copied draft material rows have no reviewed per-operation allocation | Establish correct stock flow before submit/default | Open |

| MD21 | QC roll yield source for BOM-required KG | Existing BOM hook defaults missing yield to 1; legacy `nRollWtKgPerPiece` has no verified equivalence | Six QC draft KG values are provisional | Open: authoritative yield by item/process/machine? |
| MD22 | CUTTING operation time rate | `custom_cutter_soph` exists but installed calculation uses main SOPH for non-PACK operations | Correct calculation and test before draft activation | Open: confirm cutter SOPH units/source |
