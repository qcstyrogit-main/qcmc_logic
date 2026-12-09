# Manufacturing development instructions

## Objective and authority
Make manufacturing business transactions work through standard ERPNext v16 forms and native transactions before resuming custom Production Workbench development. QCMC owns company-specific backend rules; the Workbench is optional. Do not redesign this approved architecture without user authorization. Do not create a production-output DocType merely to resolve a Time Log concern.

Before any legacy BOM upload or migration, read  and follow its source selection, field mappings, calculation and validation rules. Verify exact roll code, yield, packaging material basis and operation SOPH; never copy existing ERPNext BOM material rows as authoritative. PFTT510 is the reference pilot; do not generalize unverified mappings or activate sample BOMs before acceptance.

Read in order: , , , , , , and  and  when working on legacy standards; then , , and focused historical documents cited by the task. Latest approved MVP decisions prevail over older Workbench notes. Record conflicts as open decisions.

## Execution
Use  and  skills and compare claims with current source. Preserve unrelated changes. Read-only inspection is the default. Do not migrate, mutate transactions, deploy, commit, push, or change core without explicit task authorization. Run database tests only on an authorized disposable site; check the actual installed Frappe/ERPNext version. A test file is not execution evidence. Test standard Desk forms and REST/document APIs with production, warehouse, QA, maintenance, manager, and plant roles before Workbench acceptance. Verify inventory, accounting, payroll, cancellation, duplicates, and concurrent requests.

## Status maintenance
After every implementation batch update checklist status with source and execution evidence, current state/date/revision, test results, findings/blockers, approved decisions, and next actions.  means source exists;  requires named execution evidence. Keep PM IDs stable, append PM41 onward, and keep historical evidence. Resume pending tasks from this directory without repeating completed investigations. Business policy belongs in approved decisions, not inferred from source or a proposal.