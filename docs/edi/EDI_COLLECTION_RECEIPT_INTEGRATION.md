# Collection Receipt integration — approved development scope

Date: 2026-12-22
Scope: QCMC sales-to-collection EDI only.
Status: grouped test-only writers installed in ARIS and ARISMC; QC and MC development Collection Receipts submitted; both preview checks passed; Stage=1 wrote one OR header, two tender rows, and two application rows per company to the existing _EDI tables only. Native OR tables and live procedures remain untouched.

## Objective

Integrate the ERPNext Collection Receipt parent workflow into the existing ARIS / ARISMC EDI without changing the approved accounting design, creating ERPNext DocTypes or fields, changing AP behavior, or activating production posting.

The intended legacy representation is one legacy Official Receipt (OR) per submitted Collection Receipt. The Collection Receipt is the EDI source identity; its generated Payment Entries are the individual accounting/tender instruments that supply OR details and ledger evidence.

Standalone Customer Receive Payment Entries that are not owned by a Collection Receipt remain eligible for the existing standalone OR path.

## Verified ERPNext source model

Parent DocType: Collection Receipt.

Parent fields include name, company, customer, posting_date, receipt_no, sales_person, branch, total_received, total_allocated, total_deductions, total_taxes, total_cwt_withheld, and total_prior_credit.

Child DocType: Collection Receipt Instrument. Relevant fields:
- instrument_key, mode_of_payment, bank, reference_no, reference_date
- paid_amount, paid_to, bank_account
- payment_entry, applied_amount, unallocated_amount

Child DocType: Collection Receipt Reference. Relevant fields:
- instrument_key, reference_doctype, reference_name
- invoice_number, document_date, outstanding_amount, allocated_amount
- gross_invoice_amount, invoice_cwt, invoice_tax_details

Child DocTypes Collection Receipt Deduction and Collection Receipt Charge are instrument-scoped through instrument_key.

The generated Payment Entry carries custom_collection_receipt (parent link), custom_collection_instrument_key (owning instrument key), and custom_ref_doc (parent receipt_no). Standard Payment Entry References, taxes, deductions, and Payment Ledger Entries remain the accounting evidence. The server creates and submits one Receive / Customer Payment Entry per instrument during parent submission. Parent cancellation cancels owned child Payment Entries as a group. The children are accounting vouchers, not separate legacy OR source documents.

## Required EDI behavior

1. Intake the submitted/cancelled Collection Receipt as the grouped OR source.
2. Exclude Payment Entries where custom_collection_receipt is populated from standalone OR intake. This prevents one OR per instrument.
3. Include child Payment Entry and Payment Ledger Entry modification timestamps when determining whether the parent collection needs re-evaluation. A child PLE can change without the parent being modified.
4. Use stable queue identity CR:<Collection Receipt name> and stable receivable document map identity LIVE:Collection Receipt.
5. Validate parent/child ownership, company, customer, docstatus, instrument-key uniqueness, child Payment Entry uniqueness, and one-to-one links in both directions.
6. Create one legacy OR header for the parent, one legacy OR tender/detail row per generated Payment Entry/instrument, and invoice application rows linked to the correct instrument/check number.
7. Preserve existing legacy numbering, cash/cheque/PDC classification, bank/account mapping, customer/salesman mapping, warehouse resolution, invoice/DM dependency checks, balance checks, amount conservation, and idempotency protections.
8. Parent cancellation cancels the single mapped legacy OR and owned applications/discount memo, not each child Payment Entry as a separate OR cancellation.
9. Child Payment Ledger Entry/native reconciliation changes update the owned OR applications without creating another OR.
10. Keep standalone Payment Entry OR behavior for Customer Receive entries with no Collection Receipt owner.

## Existing EDI source findings

The canonical QC and MC receipt writers still accept a single Payment Entry and use LIVE:Payment Entry as the OR mapping identity. The queue intake currently selects Customer Receive Payment Entries without filtering custom_collection_receipt. The runner routes each OR queue row to the single-PE receipt writer.

Therefore, a multi-instrument Collection Receipt currently exposes its child Payment Entries to the old independent OR path. This is a duplicate-OR risk and must be closed before any live activation.

The current live receipt writer reads from the production QCMC linked server and, when posting is enabled, writes native tORHed, tORDet, and tORDet2. It is not a safe staging writer and must not be reused for test-table writes.

## Verified development and staging environment

- qcedsa is the SQL Server host containing the legacy ARIS and ARISMC databases.
- ERYK_WSL is a linked server from qcedsa to the local development ERPNext MariaDB, database _796697cd743ac4b2.
- QCMC is the separate linked server to production ERPNext MariaDB, database _8d91d7e272ff3204.
- Test source reads must use ERYK_WSL only. Do not read production ERPNext through QCMC for this development test path.

Both ARIS and ARISMC already contain the three staging tables:
- tORHed_EDI
- tORDet_EDI
- tORDet2_EDI

The tables are structurally aligned with their corresponding native OR header, tender/detail, and application tables. ARIS and ARISMC schemas were inspected independently. The staging tables have unique indexes:
- tORHed_EDI: unique cORNo
- tORDet_EDI: unique (cORNO, cCheckNO)
- tORDet2_EDI: unique (cORNo, cCheckNo, cDocType, cDocNo)

The six table copies inspected (three in each company database) have zero table triggers and zero foreign-key relationships. Existing staging rows were observed in both databases (7 headers, 7 tender rows, and 8 application rows per company at inspection). These rows are existing test evidence and must not be deleted, truncated, or overwritten.

The grouped test writer is dbo.sp_EDI_EG_StageCollectionReceipt_Test in both company databases. It reads ERPNext only through ERYK_WSL and writes exclusively to tORHed_EDI, tORDet_EDI, and tORDet2_EDI. Invoice identity and balance checks read tSIHed_EDI, not native tSIHed. It does not call the live receipt writer or write native OR tables, native discount memo tables, production EDI mapping/queue tables, or production ERPNext. Stage=0 is preview-only; Stage=1 is restricted to the three OR staging tables after all validations pass.

## Tax / CWT compatibility issue requiring explicit handling

The current receipt writer reads older Payment Entry Deduction rows for explicit invoice-linked CWT / mapped CM deductions, and rejects non-zero Payment Entry Taxes and Charges rows.

The Collection Receipt workflow supports instrument-scoped native Taxes and Charges rows copied to generated Payment Entries. Collection Receipt Charge identifies the instrument but not an invoice. Collection Receipt Reference has invoice_cwt and invoice_tax_details fields, but those values must be validated against the submitted invoice/payment evidence before use. Do not infer a per-invoice CWT split or silently convert a payment-level tax into invoice-level legacy CWT. Existing invoice-stage CWT must never be recognized twice.

The grouped writer must either consume an already approved, unambiguous invoice allocation or return REVIEW for unsupported tax/deduction rows. No generic pro-rata allocation is approved.

## Procedure / source files to update

Both QC and MC source copies must remain behaviorally equivalent except for company-specific constants:
- live queue intake
- live queue runner
- receipt creation
- OR application synchronization
- cancellation
- preview and reconciliation source files
- SQL Agent job documentation

The separate test-only grouped writer is implemented as dbo.sp_EDI_EG_StageCollectionReceipt_Test in ARIS and ARISMC. It reads ERPNext development data through ERYK_WSL and writes only the three existing OR _EDI tables. It does not call the current live writer or route through QCMC. The live intake, runner, application sync, cancellation, and live receipt writer remain unchanged.

## Development test execution — 2026-12-22

Read-only queue inspection returned one parent queue identity per Collection Receipt, with child Payment Entries counted as instruments rather than separate OR candidates. The observed submitted/cancelled sample includes a three-instrument MC Collection Receipt and three-instrument QC Collection Receipts. For submitted/cancelled Customer Receive Payment Entries inspected, MC had 9 CR-owned children and 12 standalone entries; QC had 11 CR-owned children and 17 standalone entries. These are source counts, not queue persistence evidence.

The user approved creating/submitting development test Collection Receipts and the resulting development ledger entries. Existing submitted Sales Invoices, customers, and items were reused; no invoice or item master was fabricated.

**QC:** Collection Receipt CR-2026-20740, customer AGES, receipt reference TCR-20261222-AGES-02, total PHP 3,570. It uses two instruments: PHP 2,000 Cash (ACC-REC-2026-00053) and PHP 1,570 BDO cheque (ACC-REC-2026-00054). Both allocations point to existing ERPNext Sales Invoice ACC-SINV-2026-00034 / legacy invoice ESI0000282. The invoice uses existing items EFB12 and EFB10, each verified active in ERPNext and the QC/MC legacy item masters. Customer AGES exists in ERPNext and the QC legacy customer master. Preview returned TEST_PREVIEW, proposed OR T389605656, customer AGES, salesman 02, warehouse GUYON, 2 instruments and 2 applications. Stage=1 returned STAGED_TO_EDI_TABLES_ONLY: 1 header, 2 tender rows, 2 application rows.

**MC:** Collection Receipt CR-2026-20749, customer AGES, receipt reference TCR-20261222-AGES-MC-01, total PHP 530. It uses PHP 300 Cash (ACC-REC-2026-00055) and PHP 230 BDO cheque (ACC-REC-2026-00056). Both allocations point to existing ERPNext Sales Invoice ACC-SINV-2026-00036 / legacy invoice ESIMC52. Its item VFL.75100 and customer AGES were verified active/present in ERPNext and the MC legacy masters. The source invoice is PHP 930 with PHP 400 previously applied, leaving PHP 530 in both ERPNext and the legacy EDI invoice balance. Preview returned TEST_PREVIEW, proposed OR T389605663, customer AGES, salesman 28, warehouse MULTI, 2 instruments and 2 applications. Stage=1 returned STAGED_TO_EDI_TABLES_ONLY: 1 header, 2 tender rows, 2 application rows.

Post-stage verification found exactly 1 row in tORHed_EDI, 2 in tORDet_EDI, and 2 in tORDet2_EDI for the generated OR in each company. The corresponding native tORHed, tORDet, and tORDet2 tables contain zero rows for those OR numbers. Re-running Stage=0 returns TEST_OR_COLLISION for each staged OR, confirming the test writer's duplicate-number guard. The other company's EDI staging tables were not touched by each test.

A first QC test attempt, CR-2026-20729, was submitted and then cancelled because the cheque reference exceeded the legacy 15-character limit. Its generated Payment Entries were cancelled with the parent; it produced no EDI staging rows. The corrected test uses CR-2026-20740 and a compliant cheque reference. Earlier review outcomes remain valid: MC CR-2026-20702 returned COLLECTION_TAX_OR_DEDUCTION_REVIEW; MC CR-2026-20682 returned LEGACY_INVOICE_IDENTITY_REVIEW; QC CR-2026-20581 returned PARENT_COMPANY_CUSTOMER_OR_STATUS_REVIEW. Those records were not altered.

The EDI test writer only stages rows into the three existing OR _EDI tables. ERPNext development submissions did create normal development GL and Payment Ledger entries. No production ERPNext, QCMC linked server, native legacy OR table, live queue/mapping, live receipt writer, SQL Agent job/schedule, ERPNext schema/migration/site flag, or production accounting data was changed.

## Required acceptance (development only; no financial posting without separate acceptance)

- Standalone Payment Entry with no Collection Receipt owner still previews through the existing OR path.
- One-instrument Collection Receipt produces one CR queue identity and no child PE OR queue identities.
- Multi-instrument Collection Receipt produces one CR queue identity and one planned legacy OR with one tender row per instrument.
- Mixed cash and cheque instruments preserve separate tender/check details under the same OR.
- All invoice applications are assigned to the correct instrument/check number.
- Multiple instruments allocating to the same invoice conserve the exact aggregate amount.
- DM and SI references preserve existing WAIT_DM and dependency handling.
- Parent cancellation produces one OR cancellation; child cancellations do not produce separate OR cancellation events.
- Child PLE modification reopens/synchronizes the parent OR application without duplicating the OR.
- Replay is idempotent; duplicate parent/child ownership and orphan child Payment Entries are review cases.
- CWT/tax rows are either processed from an approved unambiguous allocation or rejected to REVIEW; no guessed allocation and no duplicate invoice CWT.
- QC and MC tests run independently and company boundaries are enforced.
- Development ERPNext test submissions and their resulting GL/Payment Ledger entries are permitted only after explicit user approval; this approval was given for the QC and MC test receipts recorded above. Production posting, SQL Agent activation, and native legacy OR posting remain unauthorized.

## Deployment boundary

Canonical SQL source is under qcmc_logic/docs/edi. Development ERPNext source is ERYK_WSL / _796697cd743ac4b2. Production ERPNext source is QCMC / _8d91d7e272ff3204.

The two test-only grouped writer procedures were deployed as isolated stored procedures in ARIS and ARISMC. QC and MC Stage=0 previews passed, then Stage=1 wrote only to the existing OR _EDI tables: one header, two tender rows, and two application rows per test. The generated OR numbers were absent from native OR tables. No live queue intake/runner or live receipt writer was altered. Development ERPNext test receipts and their generated Payment Entries were submitted after explicit user approval, producing normal development GL/Payment Ledger entries. No production financial tables, production ERPNext, EDI queue/mapping rows, SQL Agent jobs/schedules, ERPNext schema/migrations/site flags, or production financial postings were changed.

R01/R02/R03 release gates remain separate. Do not deploy to QCMC until grouped workflow development acceptance and separate activation approval.
