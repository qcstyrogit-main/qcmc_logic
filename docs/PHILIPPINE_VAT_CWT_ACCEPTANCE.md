# ERPNext v16 Philippine VAT and CWT Acceptance

**Run date:** 2026-12-16 (Asia/Manila)  
**Environment:** Development site `erp.qcstyro.local` only.  
**Scope:** Native Sales Invoice tax templates and Tax Rules, settlement, return, and cancellation checks. No production data or source files were changed for this acceptance exercise.

## Result summary

Native inclusive VAT and negative CWT Sales Taxes and Charges Templates calculate and post the intended invoice tax amounts. The templates were created for QC Styropackaging Corporation and Multiplast Corporation using the existing company VAT and CWT accounts. They were left non-default and enabled.

T08 was initially reported as a failure because the Sales Invoice form was populated with Customer before Company. Follow-up review and Desk verification identified the native form-order dependency described under **T08 resolution** below. Selecting Company first then Customer loaded all six Tax Rules automatically; no source change or Tax Rule configuration change was needed.

QC and MC use their company-specific VAT and AR accounts. Both CWT templates post to their existing company CWT asset account. No account configuration was changed.

The test invoices in T03-T13 were created using explicit templates so their tax computation could be checked independently of Tax Rule autofill. The test rules were configured on dedicated DEMO customers only. T08 was left unsaved after the Desk behavior was observed.

## Native templates created

All six templates are enabled and `is_default = 0`. The VAT row uses **On Net Total**, 12%, existing company VAT account, and **Included in Print Rate**. CWT templates add an **On Net Total** row at −1% or −2% using the existing company CWT asset account; CWT is not included in print rate. The CWT row's native `add_deduct_tax` setting is **Deduct**.

| Company | Template | VAT account | CWT account / rate |
|---|---|---|---|
| QC Styropackaging Corporation | `VAT Inclusive 12% - QC` | `VAT - QC` | — |
| QC Styropackaging Corporation | `VAT Inclusive 12% - CWT Goods 1% - QC` | `VAT - QC` | `101100201 - CREDITABLE WITHHOLDING TAX - QC` / −1% |
| QC Styropackaging Corporation | `VAT Inclusive 12% - CWT Services 2% - QC` | `VAT - QC` | `101100201 - CREDITABLE WITHHOLDING TAX - QC` / −2% |
| Multiplast Corporation | `VAT Inclusive 12% - MC` | `VAT - MC` | — |
| Multiplast Corporation | `VAT Inclusive 12% - CWT Goods 1% - MC` | `VAT - MC` | `101100201 - CREDITABLE WITHHOLDING TAX - MC` / −1% |
| Multiplast Corporation | `VAT Inclusive 12% - CWT Services 2% - MC` | `VAT - MC` | `101100201 - CREDITABLE WITHHOLDING TAX - MC` / −2% |

The requested presentation template `DEMO VAT Inclusive 12% + CWT 1% - QC` also exists and is non-default. It uses the same VAT and CWT accounts and rates.

## Demo customers and Tax Rules

| Case | Customer | Tax Rule | Assigned template |
|---|---|---|---|
| T03 | `DEMO VAT CWT VAT CWT T03 QC` | `ACC-TAX-RULE-2026-00002` | QC services 2% |
| T04 | `DEMO VAT CWT VAT CWT T04 QC` | `ACC-TAX-RULE-2026-00003` | QC VAT only |
| T05 | `DEMO VAT CWT VAT CWT T05 MC` | `ACC-TAX-RULE-2026-00004` | MC goods 1% |
| T06 | `DEMO VAT CWT VAT CWT T06 MC` | `ACC-TAX-RULE-2026-00005` | MC services 2% |
| T07 | `DEMO VAT CWT VAT CWT T07 MC` | `ACC-TAX-RULE-2026-00006` | MC VAT only |
| T08 | `DEMO VAT CWT VAT CWT T08 MC UI` | `ACC-TAX-RULE-2026-00007` | MC goods 1% |
| T09 | `DEMO VAT CWT VAT CWT T09 Full` | `ACC-TAX-RULE-2026-00008` | QC goods 1% |
| T10 | `DEMO VAT CWT VAT CWT T10 Partial` | `ACC-TAX-RULE-2026-00009` | QC goods 1% |
| T11 | `DEMO VAT CWT VAT CWT T11 Multi` | `ACC-TAX-RULE-2026-00010` | QC goods 1% |
| T12 | `DEMO VAT CWT VAT CWT T12 Return` | `ACC-TAX-RULE-2026-00011` | QC goods 1% |
| T13 | `DEMO VAT CWT VAT CWT T13 Cancel` | `ACC-TAX-RULE-2026-00012` | QC goods 1% |

The rules use dedicated DEMO customers, matching company, Commercial customer group, Rest Of The World territory, PHP, Sales tax type, and an effective date of 2026-12-16. Existing operational customers were not changed.

## Invoice computation and GL results

For each 12% VAT-inclusive PHP 10,000.00 invoice, ERPNext produced net sales PHP 8,928.57 and output VAT PHP 1,071.43. With CWT −1%, the CWT deduction is PHP 89.29 and collectible/AR is PHP 9,910.71. With CWT −2%, the deduction is PHP 178.57 and collectible/AR is PHP 9,821.43. The tax table's net `total_taxes_and_charges` is VAT less CWT for deducted CWT rows; the individual tax rows and GL entries below show the gross VAT and separate CWT values.

| Case | Sales Invoice | Tax template | CWT | Grand total / initial outstanding | State / result |
|---|---|---|---:|---:|---|
| T03 | `ACC-SINV-2026-00054` | QC services 2% | −178.57 | 9,821.43 | Submitted; native tax amounts correct |
| T04 | `ACC-SINV-2026-00055` | QC VAT only | 0.00 | 10,000.00 | Submitted; native VAT-only amount correct |
| T05 | `ACC-SINV-2026-00056` | MC goods 1% | −89.29 | 9,910.71 | Submitted; native tax amounts correct |
| T06 | `ACC-SINV-2026-00057` | MC services 2% | −178.57 | 9,821.43 | Submitted; native tax amounts correct |
| T07 | `ACC-SINV-2026-00058` | MC VAT only | 0.00 | 10,000.00 | Submitted; native VAT-only amount correct |
| T09 | `ACC-SINV-2026-00059` | QC goods 1% | −89.29 | 9,910.71 | Submitted and fully paid |
| T10 | `ACC-SINV-2026-00060` | QC goods 1% | −89.29 | 9,910.71 | Submitted and paid in two receipts |
| T11 | `ACC-SINV-2026-00063` | QC goods 1% | −89.29 | 9,910.71 | Submitted and settled in combined receipt |
| T11 | `ACC-SINV-2026-00064` | QC goods 1% | −89.29 | 9,910.71 | Submitted and settled in combined receipt |
| T11 | `ACC-SINV-2026-00065` | QC goods 1% | −89.29 | 9,910.71 | Submitted and settled in combined receipt |
| T12 | `ACC-SINV-2026-00061` | QC goods 1% | −89.29 | 9,910.71 | Submitted; original remains outstanding |
| T12 | `ACC-SINV-2026-00066` | Return of 00061 | +89.29 reversal | −9,910.71 | Submitted return |
| T13 | `ACC-SINV-2026-00062` | QC goods 1% | −89.29 | 9,910.71 | Cancelled; reversal GL rows marked cancelled |

URLs use the development Desk base: `http://erp.qcstyro.local:8000/desk/sales-invoice/<ID>`.

### Expected GL per QC or MC invoice with 1% CWT

| Account | Debit | Credit |
|---|---:|---:|
| Accounts Receivable | 9,910.71 | — |
| Existing CWT asset | 89.29 | — |
| Sales | — | 8,928.57 |
| Output VAT | — | 1,071.43 |

The actual GL for MC invoice `ACC-SINV-2026-00056` matched these amounts: `101040101 - A/R - TRADE - MANILA - MC` debit 9,910.71; existing MC CWT account debit 89.29; `4110 - Sales - MC` credit 8,928.57; `VAT - MC` credit 1,071.43. QC goods invoices generated the same amounts against QC accounts. For the 2% QC case `ACC-SINV-2026-00054`, AR debit was 9,821.43, CWT asset debit 178.57, Sales credit 8,928.57, VAT credit 1,071.43.

### Receipts

| Case | Payment Entry | Amount | Result |
|---|---|---:|---|
| T09 full | `ACC-REC-2026-00023` | 9,910.71 | Cash debit / AR credit; invoice outstanding 0.00; no CWT deduction duplicated |
| T10 partial 1 | `ACC-REC-2026-00024` | 5,000.00 | Invoice outstanding 4,910.71; required SHORT PYMT breakdown equals 4,910.71 |
| T10 partial 2 | `ACC-REC-2026-00025` | 4,910.71 | Invoice outstanding 0.00 |
| T11 combined | `ACC-REC-2026-00026` | 29,732.13 | Three AR credits of 9,910.71; all three invoice balances 0.00 |

The T11 combined receipt debited `10101 - CASH ON HAND - QC` PHP 29,732.13 and credited QC trade AR three times for PHP 9,910.71 each. It did not create a second CWT debit.

### Return and cancellation

T12 return `ACC-SINV-2026-00066` references `ACC-SINV-2026-00061`; it posts the reversed signs, including CWT credit PHP 89.29 and VAT debit PHP 1,071.43. The source invoice remains outstanding PHP 9,910.71 because it was intentionally not paid or reconciled against the return.

T13 invoice `ACC-SINV-2026-00062` is cancelled (`docstatus = 2`). ERPNext retains the invoice's prior `outstanding_amount` value on the cancelled document; the GL rows for both original and reversal entries are marked `is_cancelled = 1`, so none remain active. This is the observed native cancellation representation.

## Acceptance matrix

| Case | Result | Evidence |
|---|---|---|
| T01 — QC VAT inclusive | PASS | T04 invoice: net 8,928.57, VAT 1,071.43, gross 10,000.00 |
| T02 — QC CWT 1% | PASS | T09 invoice: CWT 89.29 deducted; collectible 9,910.71 |
| T03 — QC CWT 2% | PASS | T03 invoice: CWT 178.57 deducted; collectible 9,821.43 |
| T04 — QC VAT-only rule | PASS | Dedicated rule resolves to QC VAT template; invoice 00055 |
| T05 — MC CWT 1% | PASS | Invoice 00056 GL uses MC accounts and expected amounts |
| T06 — MC CWT 2% | PASS | Invoice 00057 computes 178.57 CWT |
| T07 — MC VAT-only | PASS | Invoice 00058: VAT 1,071.43; gross 10,000.00 |
| T08 — MC normal Desk Tax Rule autofill | PASS WITH ORDER REQUIREMENT | Company-first then Customer loaded MC goods 1% tax rows. Initial Customer-first attempt left rows blank because native party lookup returns early without Company. |
| T09 — full payment | PASS | PE 00023 settles invoice 00059 without duplicate CWT |
| T10 — partial payment | PASS | PE 00024 + 00025 settle invoice 00060 with required underpayment breakdown |
| T11 — combined payment | PASS | PE 00026 settles three invoices; total 29,732.13; all balances zero |
| T12 — return | PASS | Return 00066 carries inverse tax signs and links to source 00061 |
| T13 — cancellation | PASS | Invoice 00062 cancelled; all related GL rows marked cancelled |
| T14 — consolidated CWT across multiple payments | PASS | Payment Entry 00027's PHP 89.29 advance reconciled to invoice 00068 after Payment Entry 00028's partial receipt; both invoice balances and both payments' unallocated balances are zero |

## T14 — Consolidated CWT Deduction Across Multiple Payments

**Environment:** development site `erp.qcstyro.local` only.  
**Customer:** `DEMO VAT CWT T14 CONSOLIDATED`  
**Tax Rule:** `ACC-TAX-RULE-2026-00013`  
**Template:** `VAT Inclusive 12% - CWT Goods 1% - QC`

The dedicated customer Tax Rule uses the existing QC VAT and CWT accounts. Both invoices were submitted with the native inclusive VAT/CWT template. No Payment Entry CWT deductions were added.

| Document | ID and development Desk URL | Amounts and result |
|---|---|---|
| Sales Invoice A | `ACC-SINV-2026-00067` — `http://erp.qcstyro.local:8000/desk/sales-invoice/ACC-SINV-2026-00067` | Total PHP 10,000.00; net sales PHP 8,928.57; VAT PHP 1,071.43; CWT deduction PHP 89.29; receivable PHP 9,910.71; outstanding after Payment Entry A PHP 0.00 |
| Payment Entry A | `ACC-REC-2026-00027` — `http://erp.qcstyro.local:8000/desk/payment-entry/ACC-REC-2026-00027` | Cash received PHP 10,000.00; allocated PHP 9,910.71 to Invoice A and PHP 89.29 left as an advance; after reconciliation, unallocated PHP 0.00 and a new PHP 89.29 reference against Invoice B |
| Sales Invoice B | `ACC-SINV-2026-00068` — `http://erp.qcstyro.local:8000/desk/sales-invoice/ACC-SINV-2026-00068` | Total PHP 10,000.00; net sales PHP 8,928.57; VAT PHP 1,071.43; CWT deduction PHP 89.29; initial receivable PHP 9,910.71; final outstanding PHP 0.00 |
| Payment Entry B | `ACC-REC-2026-00028` — `http://erp.qcstyro.local:8000/desk/payment-entry/ACC-REC-2026-00028` | Cash received and allocated PHP 9,821.42 to Invoice B; PHP 89.29 remained after this receipt; final unallocated PHP 0.00 |

Payment Entry B passed the existing Payment Entry underpayment validation with the required `SHORT PYMT` breakdown of PHP 89.29 for Invoice B. Native Payment Reconciliation then fetched Payment Entry A's unallocated PHP 89.29 advance and Invoice B's PHP 89.29 outstanding amount. The native reconciliation controller allocated the advance to Invoice B. After reconciliation, Payment Entry A has references to Invoice A (PHP 9,910.71) and Invoice B (PHP 89.29); Payment Entry B remains allocated PHP 9,821.42 to Invoice B. The system reports both invoices at zero outstanding and both Payment Entries at zero unallocated.

### Actual GL totals for T14

The posted invoice GL rows are, per invoice:

| Account | Debit | Credit |
|---|---:|---:|
| `101040101 - A/R - TRADE - MANILA - QC` | 9,910.71 | — |
| `101100201 - CREDITABLE WITHHOLDING TAX - QC` | 89.29 | — |
| `4110 - Sales - QC` | — | 8,928.57 |
| `VAT - QC` | — | 1,071.43 |

The two Payment Entries posted total cash debit PHP 19,821.42 to `10101 - CASH ON HAND - QC`. Their AR credits total PHP 19,821.42, matching the two invoice AR debits. Payment Entry A's AR credit contains PHP 9,910.71 for Invoice A and PHP 89.29 for the unallocated customer advance; native reconciliation linked that advance to Invoice B in the Payment Ledger without another GL posting.

| Combined GL account | Debit | Credit |
|---|---:|---:|
| `10101 - CASH ON HAND - QC` | 19,821.42 | — |
| `101040101 - A/R - TRADE - MANILA - QC` | 19,821.42 | 19,821.42 |
| `101100201 - CREDITABLE WITHHOLDING TAX - QC` | 178.58 | — |
| `4110 - Sales - QC` | — | 17,857.14 |
| `VAT - QC` | — | 2,142.86 |

The only CWT asset entries are the two invoice tax rows (PHP 89.29 each). Both Payment Entries have zero deduction rows, so no CWT is recognized a second time. Difference amounts were zero; no write-off, discount, or artificial accounting adjustment was posted. The reconciliation allocation is evidenced by active Payment Ledger Entries: Payment Entry A applies PHP 89.29 to Invoice B, Payment Entry B applies PHP 9,821.42 to Invoice B, and the invoice's PHP 9,910.71 receivable is fully matched.

**Validation result:** the existing Payment Entry validations permit this native multi-payment workflow when the partial payment carries its required `SHORT PYMT` breakdown. Native Payment Reconciliation applies the remaining advance successfully. Existing Add CWT functionality was not touched. No source code, production data, or EDI procedure was changed or executed.

The simple template calculation behavior and automatic Tax Rule loading are verified for both companies and each of the three template configurations. In Desk, select Company before Customer so ERPNext's party-details request has its required Company context.

## T08 resolution — Automatic Tax Template Selection

This was a native ERPNext form sequencing issue, not a Tax Rule mismatch or qcmc_logic override:

- The initial T08 Desk interaction entered Customer before Company. ERPNext's `erpnext.utils.get_party_details` in `erpnext/public/js/utils/party.js` validates that Company is present before making its party-details request. If it is blank, the function returns without requesting Tax Rule details.
- Choosing Company afterward runs the native `TransactionController.company()` sequence and `apply_default_taxes()`. That method only loads a company-default tax template; these demo templates are intentionally non-default. It does not rerun customer party details.
- Selecting Customer after Company calls the native party-details API. Its `erpnext.accounts.party.set_taxes()` path calls `get_tax_template()` and the returned template populates the invoice's taxes table.
- `qcmc_logic/hooks.py` has no Sales Invoice `doctype_js` entry. Its Sales Invoice hooks concern delivery number validation, warehouse/territory defaults and duplicate-reference warning. `sales_invoice_override.py` validates/ warns only and does not set taxes. No customization was found that intercepts Tax Rule selection.

Desk verification used an unsaved invoice form for each case, selected Company first, then selected the dedicated DEMO Customer, and inspected the populated tax rows. No invoice was saved:

| Company | Configuration | Customer used | Desk result |
|---|---|---|---|
| QC Styropackaging Corporation | VAT-only 12% | `DEMO VAT CWT VAT CWT T04 QC` | PASS — VAT - QC, 12% |
| QC Styropackaging Corporation | VAT-inclusive + CWT 1% | `DEMO VAT CWT VAT CWT T09 Full` | PASS — VAT - QC 12%, CWT - QC −1% |
| QC Styropackaging Corporation | VAT-inclusive + CWT 2% | `DEMO VAT CWT VAT CWT T03 QC` | PASS — VAT - QC 12%, CWT - QC −2% |
| Multiplast Corporation | VAT-only 12% | `DEMO VAT CWT VAT CWT T07 MC` | PASS — VAT - MC, 12% |
| Multiplast Corporation | VAT-inclusive + CWT 1% | `DEMO VAT CWT VAT CWT T05 MC` | PASS — VAT - MC 12%, CWT - MC −1% |
| Multiplast Corporation | VAT-inclusive + CWT 2% | `DEMO VAT CWT VAT CWT T06 MC` | PASS — VAT - MC 12%, CWT - MC −2% |

The corresponding native `set_taxes()` calls returned the same six templates for these customers and posting date 2026-12-16. T08 is therefore **PASS**, with the standard ERPNext sequence Company → Customer. No code correction is proposed or implemented.

## EDI compatibility discovery — invoice-stage CWT

Read-only source review of the current QC/MC Sales Invoice and Payment Entry EDI scripts found that invoice-stage CWT is not currently supported end to end. No stored procedure was executed or edited.

### Sales Invoice mapping behavior

The QC and MC Sales Invoice scripts extract `total`, `grand_total`, `total_taxes_and_charges`, and each item row's `amount`. Their current validation:

- rejects any nonzero `total_taxes_and_charges` (`tax <> 0`), so native VAT templates are already outside the mapping's current supported input shape;
- requires the legacy invoice header `grand_total` to equal the sum of invoice item `amount` values;
- creates or verifies the legacy `tSIHed.nSIAmt` at the source `grand_total`;
- requires new legacy invoice headers to have `nPaidAmt = 0`, `nPDCamt = 0`, and `nEVAT = 0`.

In the submitted development example `ACC-SINV-2026-00056`, the item amount/ERP `total` is PHP 10,000.00, `net_total` is PHP 8,928.57, `grand_total` is PHP 9,910.71, and net `total_taxes_and_charges` is PHP 982.14 (VAT PHP 1,071.43 less CWT PHP 89.29). The current EDI checks would reject this document both for nonzero tax and because `grand_total` (PHP 9,910.71) differs from item amount sum (PHP 10,000.00). Its header checks also require legacy CWT `nEVAT` to remain zero. Thus the existing Sales Invoice mapping will not currently create the corresponding legacy invoice or establish the correct legacy receivable.

### Payment Entry and collection behavior

The QC/MC cash Payment Entry mappings read the source Payment Entry amount, allocated amount, invoice grand total/outstanding, and any explicit Payment Entry deduction rows. They calculate the legacy opening balance as `nSIAmt - nPaidAmt - nPDCamt - nEVAT`; collection-time CWT is read from Payment Entry deductions and applied on the receipt detail (`tORDet2.nevat`). The OR header is required to have `nevat = 0`. They reconcile legacy remaining balance minus allocation to ERPNext invoice `outstanding_amount` and reject new collection-time CWT when legacy invoice `nEVAT` is already nonzero.

That model treats `nEVAT` as CWT already credited against the receivable and the Payment Entry deduction as a separate collection-time withholding. For invoice-stage CWT, a compatible mapping would need to establish the invoice's CWT credit and leave the ERPNext outstanding amount aligned to legacy opening balance before the first receipt. For a PHP 10,000 VAT-inclusive invoice with CWT PHP 89.29, one possible accounting representation to evaluate is legacy gross invoice amount PHP 10,000.00 with PHP 89.29 recorded as invoice CWT (`nEVAT`), producing PHP 9,910.71 balance before cash collection; subsequent cash collection would then be PHP 9,910.71 without another CWT deduction. This is an inference from the current balance equations, not an approved mapping design. Exact legacy field semantics, reporting impact, partial collections, returns, cancellations, and whether any legacy EDI trigger has separate assumptions require owner review before procedure changes.

The current Payment Entry script also rejects/guards CWT as a collection deduction when `nEVAT` is already nonzero, which prevents silently crediting CWT twice. The existing Add CWT form action and Payment Entry customization remain untouched in this task.

### EDI compatibility status

| Area | Finding | Status |
|---|---|---|
| Sales Invoice EDI with VAT/CWT tax rows | Current guards reject nonzero tax and the `grand_total != sum(item.amount)` shape produced by inclusive VAT plus CWT | NOT COMPATIBLE |
| Legacy invoice outstanding before receipt | Current invoice EDI insists `nEVAT = 0`; invoice-stage CWT must be reflected in legacy opening balance for it to match ERP outstanding | DESIGN REQUIRED |
| Payment Entry / OR collection | Current flow supports explicitly allocated collection CWT and reconciles outstanding using legacy `nEVAT`; invoice-level CWT plus a second deduction must not be counted twice | DESIGN REQUIRED |
| Stored procedures / EDI execution | Read-only code review only | NOT RUN |

No procedure changes are proposed here. Do not use invoice-stage CWT with the existing EDI flow until its invoice payload, legacy CWT field treatment, receipt arithmetic, return/cancel path and reconciliation checks are updated and separately accepted.

## Existing CWT behavior and EDI boundary

The existing customized Payment Entry CWT implementation is user-invoked through the Payment Entry form's Add CWT action and its helper calculation; the controller validates Payment Entries but does not automatically insert CWT rows on every payment. The submitted test payments above had no manually applied CWT deductions. No EDI operation was run. Existing EDI documentation contains explicit receivable document and CWT handling rules; this acceptance exercise did not alter or invoke any EDI integration.

## Repeatable production procedure (not executed)

Use the same six templates listed above, created through Frappe ORM after verifying company and account names on the production site. Keep them non-default. Confirm the company VAT account is a liability/tax account and CWT account is the existing current asset. Create customer-specific Tax Rules only for approved customers; do not change operational customer rules without approval. Validate one unsaved test invoice per company and template in a controlled non-production site first. In production, create the six templates and rules only after approval, verify rule resolution and Desk autofill, then validate tax rows and GL with a designated accounting reviewer before using them on real invoices. Do not run this procedure as part of this report.

No migrations, source edits, EDI execution, production writes, or changes to original invoices `ACC-SINV-2026-00051` through `ACC-SINV-2026-00053` were made in this exercise.
