# EDI Bridge deployment diagnostics — 2026-12-10

## Finding

**Most likely rejection layer: ChatGPT platform safety checks, before the MCP call reaches the Bridge.** The reported text, “This tool call was blocked by OpenAI's safety checks. Please double check what you are sending,” is not emitted by the Bridge source. A Bridge authorization, validation, SQL, body-size, or timeout failure would return a different error or a tool result. This is a strong inference from the error provenance, not a per-request trace: exact failed call IDs/timestamps and a request log were unavailable.

The affected requests cannot be confirmed as received by the Bridge. There is no evidence in the available Bridge logs that they reached it. The current HTTP server logs only transport exceptions; it does not record authenticated tools/call receipt or DDL outcome. Therefore absence of a log entry alone is inconclusive. The platform error wording, together with successful use of the same registered tool for similar DML-bearing procedures, points to request-specific upstream blocking.

## Evidence and path

- Active  reports profile , SQL policy , permission guard off. Local  enables procedure DDL and execution.  includes  in that profile.
-  registers , , unbounded nonempty , and  default false. Its annotations correctly identify a non-read-only, destructive, non-idempotent tool. The brief description omits the EDI scope, pinned-identity check, SQL DDL enable flag, and SQL 2008 compatibility limit. The same registration on the combined profile uses the generic  path, **not** ; see defect below.
-  enforces EDI scope (, ARIS/ARISMC), administrative mode, pinned identity and confirmation **only for profile **.  checks the DDL enable flag, initial CREATE/ALTER PROCEDURE form, and rejects standalone GO; procedure-body INSERT/UPDATE/DELETE are allowed. It then calls sqlcmd. The validator does not distinguish ARISMC from ARIS.
-  selects the profile, requires the bearer token, accepts up to 256 KB of JSON, and logs only exceptional HTTP/MCP failures.  allowlists instances and defaults sqlcmd to a 30-second timeout.  has no SQL DDL receipt instrumentation; the available runtime/tunnel logs contain no matching rejection. There is no usable per-call deployment audit.
- Read-only  on ARISMC confirmed the active Windows SQL login resolves to dbo and has sysadmin/db_owner/ALTER/CONTROL permissions. The report intentionally omits the login name. This rules against a general ARISMC DDL permission failure, but does not prove that any specific DDL compiles.
- EDI docs  T04/T06/T09 and  record the blocked MC cash ALTER, MC cheque, MC Sales Return, ARIS Sales Return consolidation, and queue self-test attempts. The same docs record successful ARIS and ARISMC deployments of payment cash, Sales Order, Delivery Note, Sales Invoice, queue, dispatcher and other procedures with persistent DML.  records the related staging evidence.
- Relevant source files are , , , , and . Listed SQL files are roughly 8–26 KB each, below the HTTP 256 KB limit even after JSON encoding. SQL complexity may still influence platform review. No exact serialized failed/successful tool arguments or Codex tool transcript were available for a byte-level comparison.

## Defects and corrective actions

1. **Combined-profile guard gap:**  routes only exact profile  through the EDI-specific confirmation/scope/identity guard. Active  invokes the generic DDL function and ignores . Correct the route to cover both EDI development profiles, with regression tests for false confirmation, wrong database/instance, wrong identity and allowed ARIS/ARISMC writes. Keep all existing safeguards.
2. **Registration description gap:** describe the actual allowed scope, required confirmation, pinned identity and administrative opt-in. The advertised  requirement currently conflicts with combined-profile behavior. Keep the destructive/non-idempotent annotations.
3. **Diagnostic gap:** add credential-free, SQL-text-free request correlation at the authenticated HTTP boundary and DDL handler: timestamp, tool name, target database, SQL byte length/hash, validation stage and outcome. This would make future platform-versus-Bridge attribution conclusive. Do not log SQL text, tokens or credentials.
4. For deployment blocked by platform safety checks, use an approved human/operator deployment channel and preserve code review and SQL safeguards. Do not rephrase or split payloads to evade platform review.

## Remaining uncertainty and safe verification

Exact failed-call timestamps, serialized payloads, platform moderation reason and matching server request IDs were unavailable. No direct evidence proves whether each blocked call reached the HTTP endpoint; the most likely answer is no. SQL compilation of the pending changes is also unverified. No live financial data, jobs, settings, triggers or procedures were changed in this investigation.

After adding request correlation, test a harmless read-only MCP call to verify logging, then submit a deliberately invalid non-mutating procedure definition under the confirmed development profile to observe a Bridge validation error without reaching SQL execution. Compare its correlation ID with an approved small DDL deployment through the normal review path. Separately validate pending SQL against SQL Server 2008 syntax and compile in an isolated development database before authorized deployment; inspect returned SQL text/errors, not only .
