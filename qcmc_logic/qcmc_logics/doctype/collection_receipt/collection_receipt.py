import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, cint
from erpnext.accounts.party import get_party_account
from erpnext.accounts.doctype.account.account import get_account_currency
from erpnext.accounts.doctype.payment_entry.payment_entry import get_outstanding_reference_documents


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_receipt_invoices(doctype, txt, searchfield, start, page_len, filters, **kwargs):
    """Search receipt invoices by the business invoice number, retaining native links."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    if doctype != "Sales Invoice" or not isinstance(filters, dict):
        return []
    company, customer = filters.get("company"), filters.get("customer")
    if not company or not customer:
        return []
    receipt = frappe.new_doc("Collection Receipt")
    receipt.company, receipt.customer = company, customer
    receipt.posting_date = filters.get("posting_date") or frappe.utils.today()
    receipt._check_preview_access()
    term = (txt or "").strip().casefold()
    rows = receipt._outstanding_invoices()
    if "underpayment_names" in filters:
        names = set(filters.get("underpayment_names") or [])
        rows = [r for r in rows if r["reference_name"] in names and r["underpayment_eligible"]]
    # Native document names are accepted only as an exact fallback for link validation.
    matches = [r for r in rows if not term or term in r["invoice_number"].casefold()
               or term == r["reference_name"].casefold()]
    matches.sort(key=lambda r: (not r["invoice_number"].casefold().startswith(term),
                                r["invoice_number"], r["reference_name"]))
    return [(r["reference_name"], r["invoice_number"], r["outstanding_amount"])
            for r in matches[cint(start):cint(start) + min(cint(page_len), 100)]]


def validate_grouped_unreconciliation(doc, method=None):
    """Protect original receipt allocations from native whole-pair unreconciliation."""
    if doc.voucher_type != "Payment Entry" or not frappe.get_meta("Payment Entry").has_field("custom_collection_receipt"):
        return
    owner = frappe.db.get_value("Payment Entry", doc.voucher_no, "custom_collection_receipt")
    if not owner:
        return  # standalone payments, including AP, follow the native flow
    payment_table = frappe.qb.DocType("Payment Entry")
    frappe.qb.from_(payment_table).select(payment_table.name).where(
        payment_table.name == doc.voucher_no).for_update().run()
    payment = frappe.get_doc("Payment Entry", doc.voucher_no)
    receipt = frappe.get_doc("Collection Receipt", owner)
    receipt.check_permission("read")
    payment.check_permission("read")
    payment.validate_payment_type_role_access()
    payment.validate_customer_territory_access()
    if (payment.docstatus != 1 or receipt.docstatus != 1
            or payment.payment_type != "Receive" or payment.party_type != "Customer"
            or payment.company != receipt.company or payment.party != receipt.customer
            or doc.company != receipt.company
            or not any(row.payment_entry == payment.name
                and row.instrument_key == payment.custom_collection_instrument_key
                for row in receipt.instruments)):
        frappe.throw(_("Invalid grouped customer payment for reconciliation reversal."))
    original = {(row.reference_doctype, row.reference_name) for row in receipt.references
                if row.instrument_key == payment.custom_collection_instrument_key}
    selected = set()
    for alloc in doc.allocations:
        key = (alloc.reference_doctype, alloc.reference_name)
        # Native Unreconcile removes every reference matching this payment/invoice.
        if key in original or key in selected or alloc.reference_doctype != "Sales Invoice":
            frappe.throw(_("Reverse original receipt allocations only by cancelling their Collection Receipt."))
        selected.add(key)
        invoice = frappe.get_doc("Sales Invoice", alloc.reference_name)
        invoice.check_permission("read")
        amount = flt(sum(flt(row.allocated_amount) for row in payment.references
            if (row.reference_doctype, row.reference_name) == key), 2)
        if (invoice.company != receipt.company or invoice.customer != receipt.customer
                or alloc.party_type != "Customer" or alloc.party != receipt.customer
                or alloc.account != payment.paid_from or amount <= 0
                or amount != flt(alloc.allocated_amount, 2)):
            frappe.throw(_("Select the complete reconciled invoice allocation for this grouped payment."))
    if not selected:
        frappe.throw(_("Select a reconciled invoice to reverse."))


class CollectionReceipt(Document):
    def validate(self):
        keys = set()
        for row in self.instruments:
            if not row.instrument_key:
                row.instrument_key = frappe.generate_hash(length=12)
            if row.instrument_key in keys:
                frappe.throw(_("Duplicate payment instrument ID."))
            keys.add(row.instrument_key)
            if flt(row.paid_amount, 2) <= 0:
                frappe.throw(_("Payment row {0}: amount must be positive.").format(row.idx))
            if row.bank_account:
                bank_account = frappe.get_doc("Bank Account", row.bank_account)
                bank_account.check_permission("read")
                if (bank_account.company != self.company or not bank_account.is_company_account
                        or bank_account.disabled or not bank_account.account):
                    frappe.throw(_("Payment row {0}: select an enabled company bank account.").format(row.idx))
                if row.bank and row.bank != bank_account.bank:
                    frappe.throw(_("Payment row {0}: bank does not match the selected bank account.").format(row.idx))
                if row.paid_to and row.paid_to != bank_account.account:
                    frappe.throw(_("Payment row {0}: receiving account must match the company bank account.").format(row.idx))
                row.bank = bank_account.bank
                row.paid_to = bank_account.account
            elif row.bank:
                frappe.throw(_("Payment row {0}: select the company bank account for the bank.").format(row.idx))
            if frappe.db.get_value("Account", row.paid_to, "company") != self.company:
                frappe.throw(_("Payment row {0}: receiving account must belong to the receipt company.").format(row.idx))
        for field in ("references", "deductions", "taxes"):
            for row in self.get(field):
                if row.instrument_key not in keys:
                    frappe.throw(_("{0} row {1}: select a valid payment instrument.").format(field, row.idx))
        for row in self.references:
            if flt(row.allocated_amount, 2) <= 0:
                frappe.throw(_("Reference row {0}: allocation must be positive.").format(row.idx))
        if self.references:
            self._refresh_reference_balances()
        self.total_received = flt(sum(flt(r.paid_amount) for r in self.instruments), 2)
        self.total_allocated = flt(sum(flt(r.allocated_amount) for r in self.references), 2)
        self.total_deductions = flt(sum(flt(r.amount) for r in self.deductions), 2)
        self.total_taxes = flt(sum((-1 if r.add_deduct_tax == "Deduct" else 1) * flt(r.tax_amount) for r in self.taxes), 2)

    def _check_preview_access(self):
        self.check_permission("write" if not self.is_new() else "create")
        if self.docstatus != 0:
            frappe.throw(_("Only draft receipts can be previewed."))
        self._check_builder_access()

    def _check_builder_access(self):
        for doctype, name in (("Company", self.company), ("Customer", self.customer)):
            frappe.get_doc(doctype, name).check_permission("read")
        if not frappe.has_permission("Payment Entry", "create"):
            frappe.throw(_("Payment Entry creation permission is required."), frappe.PermissionError)
        from qcmc_logic.customs.territory_access_permissions import (
            has_territory_access, get_user_allowed_territories,
        )
        territory = frappe.db.get_value("Customer", self.customer, "territory")
        if territory and has_territory_access() and territory not in get_user_allowed_territories(require_transactions=True):
            frappe.throw(_("Customer territory is not permitted."), frappe.PermissionError)

    @frappe.whitelist()
    def outstanding_invoices(self):
        self._check_preview_access()
        return self._outstanding_invoices()

    def _outstanding_invoices(self):
        account = get_party_account("Customer", self.customer, self.company)
        rows = get_outstanding_reference_documents(dict(
            company=self.company, party_type="Customer", party=self.customer,
            party_account=account, posting_date=self.posting_date,
            payment_type="Receive", get_outstanding_invoices=True,
            get_orders_to_be_billed=False,
        ), validate=True) or []
        result = []
        for row in rows:
            if row.get("voucher_type") != "Sales Invoice" or flt(row.get("outstanding_amount")) <= 0:
                continue
            invoice = frappe.get_doc("Sales Invoice", row.voucher_no)
            if not invoice.has_permission("read") or invoice.company != self.company or invoice.customer != self.customer:
                continue
            if row.get("payment_term"):
                continue  # term-level allocations require explicit mapping
            # Read the posted invoice's tax rows; these are informational only.
            # Do not add them to the receipt's payment-stage tax table.
            invoice_taxes = []
            for tax in invoice.taxes:
                amount = flt(tax.tax_amount_after_discount_amount, 2)
                if amount:
                    invoice_taxes.append(dict(
                        account_head=tax.account_head, description=tax.description,
                        rate=tax.rate, amount=amount,
                        is_cwt=self._is_cwt_account(tax.account_head)))
            from qcmc_logic.overrides.payment_entry import (
                _is_first_sales_invoice_payment, _has_submitted_underpayment_breakdown)
            result.append(dict(reference_name=row.voucher_no,
                underpayment_eligible=(_is_first_sales_invoice_payment(invoice.name)
                    and not _has_submitted_underpayment_breakdown(invoice.name)),
                document_date=str(row.posting_date), outstanding_amount=row.outstanding_amount,
                invoice_number=invoice.custom_invoice_number or invoice.name,
                currency=invoice.currency, net_total=invoice.net_total,
                invoice_total=invoice.grand_total, invoice_taxes=invoice_taxes,
                recognized_cwt=flt(-sum(tax["amount"] for tax in invoice_taxes
                    if tax["is_cwt"]), 2)))
        return result

    def _refresh_reference_balances(self):
        invoices = {r["reference_name"]: r for r in self._outstanding_invoices()}
        remaining = {name: flt(r["outstanding_amount"], 2) for name, r in invoices.items()}
        for row in self.references:
            if row.reference_doctype != "Sales Invoice" or row.reference_name not in invoices:
                frappe.throw(_("Reference row {0}: select an eligible outstanding Sales Invoice.").format(row.idx))
            row.document_date = invoices[row.reference_name]["document_date"]
            expected_number = invoices[row.reference_name]["invoice_number"]
            if row.invoice_number and row.invoice_number != expected_number:
                frappe.throw(_("Reference row {0}: invoice number does not match the linked Sales Invoice.").format(row.idx))
            row.invoice_number = expected_number
            row.outstanding_amount = remaining[row.reference_name]
            amount = flt(row.allocated_amount, 2)
            if amount > row.outstanding_amount:
                frappe.throw(_("Reference row {0}: applied amount exceeds the remaining invoice balance.").format(row.idx))
            remaining[row.reference_name] = flt(row.outstanding_amount - amount, 2)

    @frappe.whitelist()
    def preview_taxes(self):
        self._check_preview_access()
        return self._preview_taxes()

    def _preview_taxes(self):
        currency = frappe.db.get_value("Company", self.company, "default_currency")
        party_account = get_party_account("Customer", self.customer, self.company)
        if frappe.db.get_value("Account", party_account, "account_currency") != currency:
            frappe.throw(_("Preview currently requires a company-currency receivable account."))
        result = []
        for instrument in self.instruments:
            if flt(instrument.paid_amount) <= 0:
                frappe.throw(_("Enter a positive payment amount first."))
            if instrument.sales_taxes_and_charges_template:
                template = frappe.get_doc("Sales Taxes and Charges Template", instrument.sales_taxes_and_charges_template)
                template.check_permission("read")
                if template.company != self.company or template.disabled:
                    frappe.throw(_("Select an enabled tax template belonging to the receipt company."))
            account = frappe.get_doc("Account", instrument.paid_to)
            account.check_permission("read")
            if (account.company != self.company or account.is_group or account.account_currency != currency
                    or account.account_type not in ("Cash", "Bank")):
                frappe.throw(_("Preview currently requires a company-currency receiving ledger."))
            pe = frappe.new_doc("Payment Entry")
            pe.update(dict(payment_type="Receive", party_type="Customer", party=self.customer,
                company=self.company, posting_date=self.posting_date,
                paid_to=instrument.paid_to, paid_from_account_currency=currency,
                paid_to_account_currency=currency, source_exchange_rate=1,
                target_exchange_rate=1, paid_amount=instrument.paid_amount,
                received_amount=instrument.paid_amount, base_paid_amount=instrument.paid_amount,
                base_received_amount=instrument.paid_amount))
            source_rows = [r for r in self.taxes if r.instrument_key == instrument.instrument_key]
            for index, row in enumerate(source_rows, 1):
                tax_account = frappe.get_doc("Account", row.account_head)
                tax_account.check_permission("read")
                if (tax_account.company != self.company or tax_account.is_group
                        or get_account_currency(tax_account.name) != currency):
                    frappe.throw(_("Tax account must be a company-currency ledger of this company."))
                if row.charge_type in ("On Previous Row Amount", "On Previous Row Total"):
                    if not row.row_id:
                        row_id = index - 1
                    else:
                        row_id = cint(row.row_id)
                    if not 1 <= row_id < index:
                        frappe.throw(_("Invalid previous tax row for instrument {0}.").format(instrument.instrument_key))
                else:
                    row_id = None
                pe.append("taxes", dict(charge_type=row.charge_type, account_head=row.account_head,
                    add_deduct_tax=row.add_deduct_tax, rate=row.rate, tax_amount=row.tax_amount,
                    row_id=row_id, currency=currency, included_in_paid_amount=row.included_in_paid_amount,
                    description=row.description, cost_center=row.cost_center, project=row.project))
            pe.apply_taxes()
            pe.set_amounts_after_tax()
            result.append(dict(instrument_key=instrument.instrument_key,
                taxes=[dict(tax_amount=t.tax_amount, row_id=t.row_id) for t in pe.taxes],
                total_taxes=pe.total_taxes_and_charges,
                received_after_tax=pe.received_amount_after_tax))
        return result

    @frappe.whitelist()
    def preview_payment_entries(self):
        """Build in-memory native Payment Entries; never insert or submit."""
        self._check_preview_access()
        return [result for _, _, result in self._build_payment_entries()]

    def _build_payment_entries(self):
        self._check_builder_access()
        self.validate()
        currency = frappe.db.get_value("Company", self.company, "default_currency")
        party_account = get_party_account("Customer", self.customer, self.company)
        balances = {r["reference_name"]: flt(r["outstanding_amount"], 2)
                    for r in self._outstanding_invoices()}
        used = {}
        for row in self.references:
            if row.reference_doctype != "Sales Invoice" or row.reference_name not in balances:
                frappe.throw(_("Only eligible outstanding Sales Invoices are supported in this preview."))
            used[row.reference_name] = flt(used.get(row.reference_name, 0) + row.allocated_amount, 2)
            if used[row.reference_name] > balances[row.reference_name]:
                frappe.throw(_("Receipt allocation exceeds invoice balance: {0}").format(row.reference_name))
        tax_preview = {r["instrument_key"]: r for r in self._preview_taxes()}
        results = []
        for instrument in self.instruments:
            if "collected by" in (instrument.mode_of_payment or "").lower():
                frappe.throw(_("Intercompany collection is not supported by this preview."))
            pe = frappe.new_doc("Payment Entry")
            pe.update(dict(payment_type="Receive", naming_series="ACC-REC-.YYYY.-",
                company=self.company, party_type="Customer", party=self.customer,
                posting_date=self.posting_date, mode_of_payment=instrument.mode_of_payment,
                paid_from=party_account, paid_to=instrument.paid_to,
                paid_from_account_currency=currency, paid_to_account_currency=currency,
                source_exchange_rate=1, target_exchange_rate=1,
                paid_amount=instrument.paid_amount, received_amount=instrument.paid_amount,
                custom_ref_doc=self.receipt_no, reference_no=instrument.reference_no,
                reference_date=instrument.reference_date, bank=instrument.bank,
                bank_account=instrument.bank_account,
                bank_account_no=frappe.db.get_value("Bank Account", instrument.bank_account, "bank_account_no") if instrument.bank_account else None,
                cost_center=frappe.db.get_value("Company", self.company, "cost_center"),
                sales_taxes_and_charges_template=instrument.sales_taxes_and_charges_template))
            pe.setup_party_account_field()
            pe.apply_payment_type_role_default()
            if pe.payment_type != "Receive" or pe.party_type != "Customer" or not pe.naming_series.startswith("ACC-REC-"):
                frappe.throw(_("Collection Receipt requires the customer receipt naming series and Receive payment type."))
            pe.validate_payment_type_role_access()
            pe.validate_customer_territory_access()
            # Multiple receipt rows for one instrument/invoice become one native reference.
            allocations = {}
            for row in self.references:
                if row.instrument_key == instrument.instrument_key:
                    key = (row.reference_doctype, row.reference_name)
                    allocations[key] = flt(allocations.get(key, 0) + row.allocated_amount, 2)
            for (reference_doctype, reference_name), amount in allocations.items():
                pe.append("references", dict(reference_doctype=reference_doctype,
                    reference_name=reference_name, allocated_amount=amount,
                    outstanding_amount=balances[reference_name], exchange_rate=1))
            for row in self.deductions:
                if row.instrument_key != instrument.instrument_key:
                    continue
                account = frappe.get_doc("Account", row.account)
                account.check_permission("read")
                if account.company != self.company or account.is_group or account.account_currency != currency:
                    frappe.throw(_("Deduction account must be a company-currency ledger of this company."))
                if not row.cost_center:
                    frappe.throw(_("Deduction row {0}: Cost Center is required.").format(row.idx))
                deduction = dict(account=row.account, cost_center=row.cost_center,
                    amount=row.amount, description=row.description)
                if self._is_cwt_account(row.account):
                    frappe.throw(_("Use native Taxes and Charges for withholding, not custom CWT deductions."))
                pe.append("deductions", deduction)
            tax_rows = [r for r in self.taxes if r.instrument_key == instrument.instrument_key]
            self._validate_collection_cwt(pe, tax_rows)
            for row, computed in zip(tax_rows, tax_preview[instrument.instrument_key]["taxes"]):
                pe.append("taxes", dict(charge_type=row.charge_type, account_head=row.account_head,
                    add_deduct_tax=row.add_deduct_tax, rate=row.rate, tax_amount=computed["tax_amount"],
                    row_id=computed["row_id"], currency=currency,
                    included_in_paid_amount=row.included_in_paid_amount,
                    description=row.description, cost_center=row.cost_center, project=row.project))
            pe.set_missing_values()
            pe.set_missing_ref_details(force=True)
            pe.set_exchange_rate()
            pe.set_amounts()
            pe.apply_taxes()
            pe.set_amounts_after_tax()
            pe.set_unallocated_amount()
            pe.set_difference_amount()
            result = dict(instrument_key=instrument.instrument_key,
                allocated=pe.total_allocated_amount, unallocated=pe.unallocated_amount,
                difference=pe.difference_amount, received_after_tax=pe.received_amount_after_tax,
                taxes=pe.total_taxes_and_charges,
                underpayment_review=[name for name in used if used[name] < balances[name]
                    and any(r.reference_name == name for r in pe.references)])
            results.append((instrument, pe, result))
        self._map_underpayment_breakdown(results)
        return results

    def _is_cwt_account(self, account):
        default = frappe.db.get_value("Company", self.company, "custom_default_cwt_account")
        label = (account or "").lower()
        return bool(account and (account == default or "creditable withholding" in label or "cwt" in label))

    def _invoice_has_cwt(self, invoice):
        return any(flt(tax.tax_amount) and self._is_cwt_account(tax.account_head)
            for tax in frappe.get_all("Sales Taxes and Charges",
                filters={"parent": invoice, "parenttype": "Sales Invoice"},
                fields=["account_head", "tax_amount"]))

    def _validate_collection_cwt(self, pe, tax_rows):
        """Prevent duplicate CWT while retaining native payment tax rows."""
        if any(self._is_cwt_account(row.account_head) for row in tax_rows):
            if not pe.references:
                frappe.throw(_("Allocate invoices before applying payment-stage CWT."))
            if any(self._invoice_has_cwt(ref.reference_name) for ref in pe.references):
                frappe.throw(_("CWT is already recognized on an allocated Sales Invoice. Do not deduct it again."))

    def _map_underpayment_breakdown(self, entries):
        """Reuse native-custom PE validation, assigning classifications to the first instrument."""
        from collections import defaultdict
        future = defaultdict(float)
        for instrument, pe, preview in entries:
            for ref in pe.references:
                future[ref.reference_name] += flt(ref.allocated_amount)
        required = {}
        owners = {}
        if frappe.flags.get("_collection_receipt_posting"):
            frappe.throw(_("Nested Collection Receipt validation is not allowed."))
        try:
            for instrument, pe, result in entries:
                # Preview builds every Payment Entry in memory. No earlier
                # instrument has posted yet, so account for ALL other
                # instruments rather than only those after the current one.
                # The actual posting loop uses only future allocations since
                # earlier instruments have already reduced the outstanding.
                other_unposted = dict(future)
                for ref in pe.references:
                    other_unposted[ref.reference_name] = flt(
                        other_unposted[ref.reference_name] - ref.allocated_amount, 2)
                frappe.flags._collection_receipt_posting = {
                    "payment": pe, "future_allocations": other_unposted}
                amounts = pe.get_required_underpayment_by_invoice()
                result["underpayment_review"] = []
                for invoice, amount in amounts.items():
                    if invoice not in owners:
                        owners[invoice] = pe
                        required[invoice] = amount
                        result["underpayment_review"].append(invoice)
            totals = defaultdict(float)
            for row in self.get("underpayment_breakdown") or []:
                if row.sales_invoice not in owners:
                    frappe.throw(_("Underpayment is not required for invoice {0}.").format(row.sales_invoice))
                if not row.underpayment_type or flt(row.amount, 2) <= 0:
                    frappe.throw(_("Specify a classification and positive underpayment amount."))
                totals[row.sales_invoice] += flt(row.amount)
                owners[row.sales_invoice].append("custom_underpayment_breakdown", dict(
                    sales_invoice=row.sales_invoice, underpayment_type=row.underpayment_type,
                    underpayment_description=row.underpayment_description,
                    amount=row.amount, remarks=row.remarks))
            for instrument, pe, result in entries:
                result["underpayment_required"] = {
                    invoice: required[invoice] for invoice in required if owners[invoice] is pe}
                result["underpayment_unclassified"] = {
                    invoice: flt(required[invoice] - totals[invoice], 2)
                    for invoice in result["underpayment_required"]
                    if flt(required[invoice] - totals[invoice], 2)}
        finally:
            frappe.flags.pop("_collection_receipt_posting", None)

    @frappe.whitelist()
    def suggest_allocations(self):
        """Allocate unused instrument capacity FIFO without replacing manual allocations."""
        self._check_preview_access()
        self.validate()
        invoices = sorted(self.outstanding_invoices(),
                          key=lambda r: (r["document_date"], r["reference_name"]))
        remaining = {r["reference_name"]: flt(r["outstanding_amount"], 2) for r in invoices}
        existing = {}
        for row in self.references:
            if row.reference_doctype != "Sales Invoice" or row.reference_name not in remaining:
                frappe.throw(_("Review unsupported or no-longer-outstanding references first."))
            key = (row.instrument_key, row.reference_name)
            existing[key] = flt(existing.get(key, 0) + row.allocated_amount, 2)
            remaining[row.reference_name] = flt(remaining[row.reference_name] - row.allocated_amount, 2)
            if remaining[row.reference_name] < 0:
                frappe.throw(_("Existing allocations exceed the outstanding invoice balance."))
        preview = self.preview_payment_entries()
        result = []
        for item in preview:
            if flt(item["difference"], 2):
                frappe.throw(_("Resolve accounting difference for instrument {0} before auto allocation.").format(item["instrument_key"]))
            capacity = max(0, flt(item["unallocated"], 2))
            for invoice in invoices:
                name = invoice["reference_name"]
                amount = min(capacity, remaining[name])
                if amount <= 0:
                    continue
                result.append(dict(instrument_key=item["instrument_key"],
                    reference_doctype="Sales Invoice", reference_name=name,
                    document_date=invoice["document_date"],
                    invoice_number=invoice["invoice_number"],
                    outstanding_amount=invoice["outstanding_amount"],
                    additional_allocation=amount))
                remaining[name] = flt(remaining[name] - amount, 2)
                capacity = flt(capacity - amount, 2)
                if capacity <= 0:
                    break
        return result

    def before_submit(self):
        self._prepared_payment_entries = self._prepare_group_submission()

    def _prepare_group_submission(self):
        self.check_permission("submit")
        if not self.instruments or any(row.payment_entry for row in self.instruments):
            frappe.throw(_("Receipt must contain instruments without existing Payment Entries."))
        if not frappe.get_meta("Payment Entry").has_field("custom_collection_receipt"):
            frappe.throw(_("Collection Receipt ownership migration is required."))
        receipt_table = frappe.qb.DocType("Collection Receipt")
        frappe.qb.from_(receipt_table).select(receipt_table.name).where(
            receipt_table.name == self.name).for_update().run()
        if frappe.db.get_value("Collection Receipt", self.name, "docstatus") != 0:
            frappe.throw(_("Only a persisted draft receipt can be submitted."))
        if frappe.db.exists("Payment Entry", {"custom_collection_receipt": self.name}):
            frappe.throw(_("Payment Entries already exist for this receipt."))
        invoice_table = frappe.qb.DocType("Sales Invoice")
        names = {row.reference_name for row in self.references if row.reference_name}
        for name in sorted(names):
            frappe.qb.from_(invoice_table).select(invoice_table.name).where(
                invoice_table.name == name).for_update().run()
        return self._build_payment_entries()

    def on_submit(self):
        self._post_group(self._prepared_payment_entries)

    def _post_group(self, entries):
        """Internal posting implementation; not invoked while submission guard is active."""
        if self.docstatus != 1 or self._action != "submit":
            frappe.throw(_("Payment group may only be posted during receipt submission."))
        if any(row.payment_entry for row in self.instruments):
            frappe.throw(_("Receipt already contains generated Payment Entries."))
        if not frappe.has_permission("Payment Entry", "submit"):
            frappe.throw(_("Payment Entry submit permission is required."), frappe.PermissionError)
        for instrument, pe, result in entries:
            if flt(result["difference"], 2) or flt(result["unallocated"], 2) < 0:
                frappe.throw(_("Resolve the instrument accounting difference before submitting."))
            if result["underpayment_unclassified"]:
                frappe.throw(_("Receipt underpayment requires classification before posting."))
        # Keep native validation and permissions. Never commit inside this transaction.
        # Future allocations are trusted only within this server-side posting loop.
        future = {}
        for instrument, payment, preview in entries:
            for ref in payment.references:
                future[ref.reference_name] = flt(
                    future.get(ref.reference_name, 0) + ref.allocated_amount, 2)
        if frappe.flags.get("_collection_receipt_posting"):
            frappe.throw(_("Nested Collection Receipt posting is not allowed."))
        try:
            for instrument, pe, result in entries:
                for ref in pe.references:
                    future[ref.reference_name] = flt(
                        future[ref.reference_name] - ref.allocated_amount, 2)
                pe.custom_collection_receipt = self.name
                pe.custom_collection_instrument_key = instrument.instrument_key
                frappe.flags._collection_receipt_posting = {
                    "payment": pe, "future_allocations": dict(future),
                    "receipt": self.name, "instrument_key": instrument.instrument_key}
                pe.insert()
                pe.submit()
                instrument.db_set("payment_entry", pe.name, update_modified=False)
                instrument.db_set("applied_amount", pe.total_allocated_amount, update_modified=False)
                instrument.db_set("unallocated_amount", pe.unallocated_amount, update_modified=False)
        finally:
            frappe.flags.pop("_collection_receipt_posting", None)

    def before_cancel(self):
        self.check_permission("cancel")

    def on_cancel(self):
        # Frappe has persisted the parent's cancelled status at this point.
        # Cancel owned children before the parent's backlink check, atomically.
        self._cancel_group()

    def _cancel_group(self):
        """Internal reversal implementation, not connected until acceptance."""
        if self.docstatus != 2 or self._action != "cancel":
            frappe.throw(_("Payment group may only be reversed during receipt cancellation."))
        names = [row.payment_entry for row in self.instruments]
        if not all(names) or len(set(names)) != len(names):
            frappe.throw(_("Incomplete or duplicate Payment Entry links."))
        payments = []
        for instrument in reversed(self.instruments):
            payment = frappe.get_doc("Payment Entry", instrument.payment_entry)
            payment.check_permission("cancel")
            if (payment.docstatus != 1 or payment.company != self.company
                    or payment.party != self.customer or payment.custom_ref_doc != self.receipt_no
                    or payment.custom_collection_receipt != self.name
                    or payment.custom_collection_instrument_key != instrument.instrument_key):
                frappe.throw(_("Invalid generated Payment Entry: {0}").format(payment.name))
            payments.append(payment)
        if frappe.flags.get("_collection_receipt_cancelling"):
            frappe.throw(_("Nested Collection Receipt cancellation is not allowed."))
        try:
            for payment in payments:
                frappe.flags._collection_receipt_cancelling = {
                    "payment": payment, "receipt": self.name,
                    "instrument_key": payment.custom_collection_instrument_key}
                payment.cancel()
        finally:
            frappe.flags.pop("_collection_receipt_cancelling", None)
