# Native legacy SQL reference lookup — preparation 2026-12-11

Goal: user-initiated live reference lookup, not EDI or automatic Work Order creation. Preserve existing legacy_job_order_import.py and legacy_job_order_setup.py, including unique Work Order reference semantics. Do not assume those fields suit multiple Process Cards.

Verified: WSL erpnext-v16, qcmc_admin, development ERP API pong; MRP.dbo.T_JOFG schema via Bridge SQL metadata (not FreeTDS runtime proof). pyproject has no pyodbc dependency. Existing importer is local-only MC CUPRT queue with explicit approvals.

## Runtime preflight
On WSL and production separately, inspect installed Legacy SQL skill and underlying reader service without displaying secrets. Identify service identity, approved MRP query interface, TLS settings, driver, credential storage. As bench service user verify bench env/bin/python can import pyodbc and enumerate ODBC drivers; execute parameterized SELECT using approved read-only identity and existing TLS policy. If service already exposes a suitable bounded API, compare reusing it versus direct ODBC; default direct ODBC only after service-user verification. Do not weaken TLS or reuse administrative Bridge credentials. Do not deploy or install packages in production without approval.

## Proposed module
qcmc_logic/integrations/legacy_sql/ with connection, job_orders, permissions, api and tests. Disabled by default per site. Credentials provisioned outside source, fixed MRP database, SELECT-only SQL principal limited to required tables/views. Finite connection/query timeouts, bounded concurrency and result counts. No generic SQL endpoint. No SQL write, scheduler, staging table or ERPNext automatic document creation.

Fixed parameterized exact lookup: SELECT TOP (2) cCompanycode,cJONO,cProdCode,cProdDesc,nJOQty,nQtyProduced,nJOBal,cMachCode,cProcessCode,cStatus,dJODate,dDueDate,cSOno FROM dbo.T_JOFG WHERE cCompanycode=? AND cJONO=?. Trim returned char fields; reject ambiguous results. Validate requested ERP company against user permissions and approved mapping; no guest; require relevant document permission and explicit role. Validate input length and company, avoid logging credentials or raw DB errors. Search prefix optional after exact lookup acceptance. Keep historical snapshot of selected reference on target record; never alter legacy source. Target DocType and whether one JO may be referenced by multiple documents require confirmation before form integration.

## Acceptance
- WSL and production service-user read-only connectivity independently verified.
- QC 26FP001376 returns PFTT510 and 40000 based on prior documented comparison, reconcile live values.
- MC example verified from source.
- Not found, duplicate source, invalid input, cross-company denied, guest denied, timeout/offline, feature disabled.
- Mocked tests plus live SELECT proof; no live legacy writes.
- Existing importer regression unchanged; no migration or production rollout in preparation phase.

Status: preparation and metadata inspection only; runtime preflight blocked by lack of a dedicated bench Python/FreeTDS probe in current Bridge fixed-task interface. No code or transactional changes made.
