# Maintenance Job Order revised workflow

Maintenance Job Order is the maintenance transaction. This change does not create Asset Repair records or alter its separate workflow.

Production sections follow Draft → Submitted → Active → Completed or VOS. RM and Motorpool sections start directly at Submitted, then follow Active → Completed or VOS. VOS means **Valid Out of Service** and is a separate terminal result.

Each role in the following table owns entry into its status. Production creates Draft; a foreman performs Submit; matching Maintenance performs Tag as Active. RM and Motorpool create Submitted directly. Only matching Maintenance can encode Job Reports while Active and select Complete or VOS.

| Section | Initial state / creator | Submit to Submitted | Tag as Active / Job Report / Complete / VOS |
| --- | --- | --- | --- |
| GUYONG - PRODUCTION | Draft / Production - SMB | Production Foreman - SMB | Maintenance - SMB |
| STA CLARA - PRODUCTION | Draft / Production - STCLA | Production Foreman - STCLA | Maintenance - STCLA |
| MC - PRODUCTION | Draft / Production - MC | Production Foreman - MC | Maintenance - MC |
| MC - RM | Submitted / RM - MC | Already Submitted | Maintenance - MC |
| GUYONG - RM | Submitted / RM - SMB | Already Submitted | Maintenance - SMB |
| STA CLARA - RM | Submitted / RM - STCLA | Already Submitted | Maintenance - STCLA |
| MC - MOTORPOOL | Submitted / Motorpool_PR_MC_lv1 | Already Submitted | Maintenance - MC |
| GUYONG - MOTORPOOL | Submitted / Motorpool_PR_QC_lv1 | Already Submitted | Maintenance - SMB |
| STA CLARA - MOTORPOOL | Submitted / Motorpool_PR_QC_lv1 | Already Submitted | Maintenance - STCLA |

## Controls and assumptions

- The existing Section field distinguishes SMB/Guyong, STCLA/Sta Clara, and MC. For `Motorpool_PR_QC_lv1`, the destination is automatically derived from the authenticated requestor's active Employee `custom_location`, falling back to User `location` only when no employee location is available. Guyong/SMB maps to GUYONG - MOTORPOOL, and Sta. Clara/STCLA maps to STA CLARA - MOTORPOOL. Only that destination is offered; API creation at the other site is rejected. Missing, unsupported or conflicting locations block Motorpool QC creation with a clear setup message. EDSA Motorpool requests use the existing Machine Shop Job Request module, section `Edsa - Motorpool`; no Maintenance - EDSA role or Maintenance Job Order route is retained. The form provides a notice and navigation button, and the backend refuses EDSA Motorpool creation in Maintenance Job Order. Existing Machine Shop Job Request permissions and Role Profile/Job Request Section authorization still apply. Existing saved jobs retain their section. No Request Flow field is added.
- New jobs start in the configured section state. Frappe assumes a single first workflow state. A narrowly scoped instance validator, bound by `before_validate`, permits authorized new RM/Motorpool jobs to start Submitted; ordinary production and existing-document validation still use the native validator.
- All new business states retain Frappe `docstatus=0`. Existing `docstatus=1` records retain that status. Maintenance receives Submit permission because Frappe requires it to update legacy submitted documents; the controller rejects direct document-status changes.
- Roles and ordered transitions are enforced for both workflow actions and direct document/API saves. The role entering the destination state performs the transition. Editing without a transition requires the current state's role.
- Section is immutable after creation. Request details must be saved separately before advancing to Submitted or Active. Active permits edits only to Work Instruction, Breakdown Code, and Job Report rows. Job Reports have Date Started, Date Finished (both Datetime), Attended By (Data), Action Taken and Remarks (Small Text). Reports can be filled in or corrected while Active. Before Completed or VOS, at least one report is required and every encoded row must contain the first four fields; Remarks is optional. Date Finished cannot precede Date Started. Direct child-document writes are blocked for MJO rows; use the parent so role and state checks execute. The guard does not affect unrelated Asset Repair rows using the shared Job Report DocType.
- Completed and VOS require at least one complete Job Report. Both record the decision user/time and are read-only, including their Job Reports. No rejection, cancellation, reopening, additional approval, or Closed state is introduced.
- Version tracking remains enabled. A Workflow comment records every status change, including direct API saves and initial creation, with the comment's author/time.
- The role setup reconciles both DocPerm and overriding Custom DocPerm for Maintenance Job Order. Roles are seeded if absent; no users are automatically assigned roles. Existing unrelated role assignments and permissions on other transactions are preserved.
- The Approved state is removed. The migration maps existing Approved jobs to Submitted so Maintenance must explicitly activate them; existing RM/Motorpool Draft jobs become Submitted. Every migration status change is recorded. Existing Active jobs and their status are preserved.

## Implementation

- `qcmc_logic/customs/maintenance_job_order.py`: section/role configuration, native workflow, initial-state compatibility, backend controls, Job Report validation, completion metadata, permissions, audit comments, and form configuration API.
- `qcmc_logic/public/js/maintenance_job_order.js`: server-provided section choices and roles, initial-state selection, status indicators, active Job Report editing and terminal read-only controls. Section remains selectable on new jobs even before a route exists.
- `qcmc_logic/hooks.py`: before-validation preparation, validation of legacy updates, transition audit and cancellation guard.
- `qcmc_logic/patches/revise_maintenance_job_workflow.py`: setup and legacy-state migration; registered in patches.txt. `remove_edsa_motorpool_maintenance_route` reconciles the intended routes and retires the cancelled EDSA maintenance role.
- Targeted fixtures: Maintenance Job Order, Job Report, Maintenance Job Order Approval, related permissions, and missing role/state/action definitions. Other fixture records are preserved.

## Verification

```sh
/home/qcmc_admin/frappe-bench/env/bin/python -m unittest qcmc_logic.tests.test_maintenance_job_controls -v
node qcmc_logic/tests/test_maintenance_job_ui.cjs
node --check qcmc_logic/public/js/maintenance_job_order.js
```

Twenty-five focused tests cover all nine routes and both terminal results, initial states, destination-role checks, skipped/reverse transitions, immutable sections, Active-only Job Reports, server-controlled completion metadata, normalized dates, legacy document status, native initial-state compatibility, transition audit and direct child-API protection.

Additional rollback-only live checks verified auto-routing with no posted section and rejection of wrong-site creation for both Guyong and Sta. Clara, using simulated User Location values without changing user profiles.

The JavaScript controls test covers new-section selection, correct/wrong-site Job Report access and read-only terminal jobs.

The setup was applied to `erp.qcstyro.local`. Eighteen rollback-only database scenarios exercised every route to both Completed and VOS through the installed workflow API, including full JSON Job Report saves and terminal edit rejection. No test orders were retained; the existing Active order was preserved. Effective permissions were separately evaluated for all 14 business roles. Tests simulate roles within the verification process; browser testing with assigned end-user accounts remains a follow-up.

## User acceptance

1. Assign the table's roles to the actual requester, foreman and maintenance users or their role profiles.
2. Configure the location of Motorpool QC requestors on their active Employee record (preferred) or User record. Six of the eight enabled Motorpool QC users now have locations copied from unique active employee full-name matches: two Guyong and four EDSA. The remaining two require confirmed locations. EDSA users should use Machine Shop Job Request and its existing profile mapping; their locations are not changed to another site. Refresh the form. Verify that new users can choose an eligible section and that RM/Motorpool requests save directly as Submitted.
3. Verify foreman-only Submit and location Maintenance-only Tag as Active.
4. While Active, encode Job Report dates, Attended By, Action Taken and optional Remarks. Save partial reports and confirm they can be completed/corrected while Active. Try a reversed date range and confirm it is rejected.
5. Verify Complete and VOS independently, including the required complete Job Report and terminal read-only behavior.
6. Confirm wrong-location users cannot edit work logs or execute actions through Desk or the API.

## Job Report replacement

`replace_maintenance_activity_with_job_report` updates the existing shared `Job Report` child DocType and attaches it as `Maintenance Job Order.job_report`, replacing the Activity Log field. No Activity rows existed on the live site at rollout. For other sites with legacy activities, the patch copies their work text to Action Taken, preserves encoder/time provenance in Remarks, and keeps the original activity rows archived. It does not invent work dates or attendance. Mapping names are deterministic for repeatable migration.

After the change, all 18 rollback-only route/completion scenarios passed with Job Report data. The checks rejected missing/incomplete reports, direct child updates and terminal report edits. Active partial reports were saved and completed through full JSON document updates. Existing real order/report counts were unchanged.
