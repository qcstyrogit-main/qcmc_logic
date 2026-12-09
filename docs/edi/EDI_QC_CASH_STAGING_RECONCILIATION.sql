-- QC cash pilot staging reconciliation. Run in ARIS on qcedsa.
-- One row per mapped receipt. Aggregate staging details before joining.
-- Reconstruct the MariaDB identifier delimiters before executing the fixed query.
DECLARE @report nvarchar(max);
SET @report = CONVERT(nvarchar(max), N'WITH SourcePayment AS (
    SELECT * FROM OPENQUERY(ERYK_WSL, ''SELECT p.name,p.docstatus,p.paid_amount,p.total_allocated_amount,CAST(IFNULL(SUM(l.amount),0) AS DECIMAL(28,9)) AS ledger_amount,CAST(COUNT(l.name) AS SIGNED) AS ledger_count
        FROM {identifier_quote}_796697cd743ac4b2{identifier_quote}.{identifier_quote}tabPayment Entry{identifier_quote} p
        LEFT JOIN {identifier_quote}_796697cd743ac4b2{identifier_quote}.{identifier_quote}tabPayment Ledger Entry{identifier_quote} l
            ON l.voucher_type = ''''Payment Entry'''' AND l.voucher_no = p.name AND l.delinked = 0
        WHERE p.company = ''''QC Styropackaging Corporation'''' AND p.payment_type = ''''Receive''''
        GROUP BY p.name,p.docstatus,p.paid_amount,p.total_allocated_amount'')
),
Instrument AS (
    SELECT cORNo, COUNT(*) AS instrument_count,
        SUM(nAmt) AS cash_amount, SUM(nAppliedAmt) AS applied_cash
    FROM dbo.tORDet_EDI GROUP BY cORNo
),
Application AS (
    SELECT cORNo, COUNT(*) AS application_count,
        SUM(CASE WHEN cDocType = ''SI'' THEN 1 ELSE 0 END) AS invoice_count,
        SUM(CASE WHEN cDocType = ''CM'' THEN 1 ELSE 0 END) AS memo_count,
        NULLIF(MAX(CASE WHEN cDocType = ''CM'' THEN cDocNo ELSE '''' END),'''') AS memo_number,
        SUM(CASE WHEN cDocType = ''SI'' THEN nAmtApplied + nevat ELSE 0 END) AS invoice_allocation,
        SUM(CASE WHEN cDocType = ''CM'' THEN -nAmtApplied ELSE 0 END) AS discount_amount,
        SUM(nAmtApplied) AS net_cash, SUM(nevat) AS withholding
    FROM dbo.tORDet2_EDI GROUP BY cORNo
)
SELECT map.SourceDocumentNo AS PaymentEntry, map.LegacyDocumentNo AS Receipt,
    a.memo_number AS DiscountMemo, p.docstatus AS SourceStatus,
    p.paid_amount AS ERPCash, i.cash_amount AS StagedCash,
    p.total_allocated_amount AS ERPAllocation, -p.ledger_amount AS LedgerAllocation,
    a.invoice_allocation AS StagedAllocation, a.withholding AS CWT, a.discount_amount AS Discount,
    CASE
        WHEN p.name IS NULL THEN ''SOURCE_MISSING''
        WHEN p.docstatus <> 1 THEN ''SOURCE_NOT_SUBMITTED''
        WHEN h.cORNo IS NULL THEN ''STAGING_MISSING''
        WHEN live.cORNo IS NOT NULL OR live_memo.cMemoNo IS NOT NULL THEN ''LIVE_NUMBER_PRESENT''
        WHEN h.cstatus <> ''ACTIVE'' OR ISNULL(i.instrument_count,0) <> 1
            OR ISNULL(a.invoice_count,0) <> 1 OR p.ledger_count <> 1
            OR a.memo_count > 1 OR a.application_count <> 1 + a.memo_count
            THEN ''ROW_MISMATCH''
        WHEN a.memo_count = 1 AND (
            cm_map.LegacyDocumentNo IS NULL OR cm_map.LegacyDocumentNo <> a.memo_number
            OR cm.cMemoNo IS NULL OR cm.nTotalAmt <> a.discount_amount
            OR cm.nAmtPaid <> a.discount_amount OR cm.cMemoType <> ''CM''
            OR (SELECT COUNT(*) FROM dbo.tDMCMDet_EDI d WHERE d.cMemoNo = cm.cMemoNo) <> 1
            OR NOT EXISTS (SELECT 1 FROM dbo.tDMCMDet_EDI d WHERE d.cMemoNo = cm.cMemoNo AND d.nAmt = a.discount_amount)
            OR EXISTS (SELECT 1 FROM dbo.tDMCMDet2_EDI d WHERE d.cMemoNo = cm.cMemoNo))
            THEN ''MEMO_MISMATCH''
        WHEN a.memo_count = 0 AND cm_map.LegacyDocumentNo IS NOT NULL THEN ''MEMO_MISMATCH''
        WHEN p.paid_amount <> i.cash_amount OR i.applied_cash <> i.cash_amount
            OR a.net_cash <> i.cash_amount OR h.nevat <> a.withholding
            OR p.total_allocated_amount <> a.invoice_allocation
            OR -p.ledger_amount <> a.invoice_allocation
            THEN ''AMOUNT_MISMATCH''
        ELSE ''MATCH''
    END AS Reconciliation
FROM dbo.tEDIReceivableDocumentMap map
LEFT JOIN SourcePayment p ON p.name COLLATE DATABASE_DEFAULT = map.SourceDocumentNo
LEFT JOIN dbo.tORHed_EDI h ON h.cORNo = map.LegacyDocumentNo
LEFT JOIN dbo.tORHed live ON live.cORNo = map.LegacyDocumentNo
LEFT JOIN Instrument i ON i.cORNo = map.LegacyDocumentNo
LEFT JOIN Application a ON a.cORNo = map.LegacyDocumentNo
LEFT JOIN dbo.tEDIReceivableDocumentMap cm_map
    ON cm_map.SourceCompany = map.SourceCompany AND cm_map.SourceDocType = map.SourceDocType
    AND cm_map.SourceDocumentNo = map.SourceDocumentNo
    AND cm_map.SourceDetailKey = ''COLLECTION-DISCOUNT'' AND cm_map.LegacyDocType = ''CM''
LEFT JOIN dbo.tDMCMHed_EDI cm ON cm.cMemoNo = a.memo_number
LEFT JOIN dbo.tDMCMHed live_memo ON live_memo.cMemoNo = a.memo_number
WHERE map.SourceCompany = ''QC Styropackaging Corporation''
    AND map.SourceDocType = ''Payment Entry'' AND map.SourceDetailKey = ''''
    AND map.LegacyDocType = ''OR''
ORDER BY map.SourceDocumentNo;
');
SET @report = REPLACE(@report, N'{identifier_quote}', NCHAR(96));
EXEC sys.sp_executesql @report;
