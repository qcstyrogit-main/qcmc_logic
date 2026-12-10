"""Parse payment advice as text, never execute HTML."""
from html.parser import HTMLParser
from decimal import Decimal
import re
from datetime import date, datetime


class Rows(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
            self.cell = None


def amount(value):
    value = value.strip().replace(",", "")
    if not re.fullmatch(r"[+-]?[0-9]+(?:[.][0-9]{1,2})?", value):
        raise ValueError("Invalid monetary amount: " + value[:60])
    return Decimal(value)


def parse_advice(html):
    parser = Rows()
    parser.feed(html)
    rows = parser.rows
    names = {"PUREGOLD PRICE CLUB INC.", "AYAGOLD RETAILERS, INC."}
    payer = next((c.upper() for row in rows for c in row if c.upper() in names), None)
    if not payer:
        raise ValueError("Unsupported payment advice payer.")
    labels = {}
    for row in rows:
        for i, cell in enumerate(row[:-1]):
            key = cell.lower().rstrip(":")
            if key in {"transaction no.", "check date", "postdate", "run date/time", "amount", "payee"}:
                labels[key] = row[i+1]
    ref = labels.get("transaction no.", "")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,40}", ref):
        raise ValueError("Missing or invalid transaction reference.")
    check_date = date.fromisoformat(labels["check date"]).isoformat()
    run_date = datetime.fromisoformat(labels["run date/time"]).date().isoformat()
    payment = re.fullmatch(r"PHP *[*]+ *([0-9,]+(?:[.][0-9]{1,2})?) *[*]+", labels.get("amount", ""), re.I)
    if not payment:
        raise ValueError("Missing or invalid PHP payment amount.")
    expected = amount(payment.group(1))
    header = ["loc", "invoice number", "purchase order", "original/bal amount", "wht amount", "paid amount (net)", "balance", "description", "terms"]
    active = False
    lines = []
    declared = None
    for row in rows:
        if [c.lower() for c in row] == header:
            active = True
            continue
        if not active:
            continue
        if row and row[0].upper() == "TOTALS:":
            if len(row) != 8:
                raise ValueError("Unexpected totals layout.")
            declared = tuple(amount(row[i]) for i in (2, 3, 4))
            break
        if len(row) != 9 or not row[1]:
            raise ValueError("Unexpected payment detail layout.")
        gross, wht, net = (amount(row[i]) for i in (3, 4, 5))
        if gross + wht != net:
            raise ValueError("Line does not reconcile: " + row[1])
        lines.append(dict(line_number=len(lines)+1, source_document_type="Invoice" if gross >= 0 else "Adjustment",
                          source_document_number=row[1], source_customer_code=row[0], source_amount=str(gross),
                          withholding_tax_amount=str(wht), allocated_amount=str(net), match_status="Unmatched",
                          review_note="Source net amount only; not an approved allocation. Description: " + row[7]))
    if not lines or declared is None:
        raise ValueError("Payment detail table or totals missing.")
    sums = tuple(sum((Decimal(line[key]) for line in lines), Decimal("0")) for key in ("source_amount", "withholding_tax_amount", "allocated_amount"))
    if sums != declared or sums[2] != expected:
        raise ValueError("Detail totals do not reconcile with payment advice.")
    return dict(remittance_reference=ref, payer_name=payer, check_date=check_date, remittance_date=run_date,
                gross_amount=str(sums[0]), withholding_tax_amount=str(sums[1]), net_amount=str(sums[2]), lines=lines,
                posting_period=labels.get("postdate", ""), payee=labels.get("payee", ""))
