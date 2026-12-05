"""Synthetic invoice texts (no real data). Each has internally consistent arithmetic."""

AR_DIGITS = str.maketrans("0123456789.,%", "٠١٢٣٤٥٦٧٨٩٫٬٪")


def to_arabic_digits(text: str) -> str:
    return text.translate(AR_DIGITS)


SAMPLE_EN = """\
Al Noor Supplies
Tax Invoice
VAT Number: 300000000000003
Invoice No: INV-77
Invoice Date: 2026-11-25
Due Date: 2026-12-25
PO Number: PO-1001
IBAN: SA03 8000 0000 6080 1016 7519

Description Qty Unit Price Total
LAP-01 Laptop 10 3,360.00 33,600.00

Subtotal 33,600.00
VAT (15%) 5,040.00
Total 38,640.00
"""

_AR_RAW = """\
شركة النور للتوريدات
فاتورة ضريبية
الرقم الضريبي: 300000000000003
رقم الفاتورة: INV-88
التاريخ: 2026-11-25
رقم أمر الشراء: PO-1002
الوصف الكمية سعر الوحدة الإجمالي
LAP-02 حاسوب 5 2,000.00 10,000.00
المجموع الفرعي 10,000.00
ضريبة القيمة المضافة 15% 1,500.00
الإجمالي 11,500.00
"""

# Arabic labels with Arabic-Indic digits everywhere a digit appears (Latin SKU/IDs stay Latin).
SAMPLE_AR = "\n".join(
    line if line.startswith(("LAP-", "رقم الفاتورة")) else to_arabic_digits(line)
    for line in _AR_RAW.splitlines()
) + "\n"

SAMPLE_BILINGUAL = """\
Al Noor Supplies شركة النور للتوريدات
Tax Invoice / فاتورة ضريبية
VAT Number / الرقم الضريبي: 300000000000003
Invoice No / رقم الفاتورة: INV-99
Date / التاريخ: 25/11/2026
PO No / رقم أمر الشراء: PO-1003
Description / الوصف   Qty / الكمية   Unit Price / سعر الوحدة   Total / الإجمالي
MON-07 Monitor شاشة 4 1,250.50 5,002.00
KEY-03 Keyboard لوحة مفاتيح 10 80.00 800.00
Subtotal / المجموع الفرعي 5,802.00
VAT 15% / ضريبة القيمة المضافة 870.30
Total / الإجمالي 6,672.30
"""

SAMPLE_CREDIT_EN = """\
Al Noor Supplies
Credit Note
VAT Number: 300000000000003
Credit Note No: CN-10
Invoice Date: 2026-11-12
Original Invoice: INV-77
PO Number: PO-1001
Currency: USD

Description Qty Unit Price Total
LAP-01 Laptop return 2 -500.00 -1,000.00

Subtotal -1,000.00
VAT (15%) -150.00
Total -1,150.00
"""

_CREDIT_AR_RAW = """\
شركة النور للتوريدات
إشعار دائن
الرقم الضريبي: 300000000000003
رقم الفاتورة: CN-20
التاريخ: 2026-11-12
الفاتورة الأصلية: INV-88
رقم أمر الشراء: PO-1002
الوصف الكمية سعر الوحدة الإجمالي
LAP-02 حاسوب 1 200.00 200.00
المجموع الفرعي 200.00
ضريبة القيمة المضافة 15% 30.00
الإجمالي 230.00
"""

SAMPLE_CREDIT_AR = "\n".join(
    line if line.startswith(("LAP-", "رقم الفاتورة", "الفاتورة")) else to_arabic_digits(line)
    for line in _CREDIT_AR_RAW.splitlines()
) + "\n"

SAMPLE_CREDIT_BI = """\
Al Noor Supplies شركة النور للتوريدات
Credit Note / إشعار دائن
VAT Number / الرقم الضريبي: 300000000000003
Credit Note No / رقم الإشعار: CN-30
Date / التاريخ: 2026-11-12
Original Invoice / فاتورة مرجعية: INV-99
Currency / العملة: EUR
Description / الوصف   Qty / الكمية   Unit Price / سعر الوحدة   Total / الإجمالي
MON-07 Monitor شاشة 1 100.00 100.00
Subtotal / المجموع الفرعي 100.00
VAT 15% / ضريبة القيمة المضافة 15.00
Total / الإجمالي 115.00
"""

SAMPLE_USD_INVOICE = """\
Al Noor Supplies
Tax Invoice
VAT Number: 300000000000003
Invoice No: INV-USD-1
Invoice Date: 2026-11-10
PO Number: PO-1001
Currency: USD
IBAN: SA03 8000 0000 6080 1016 7519

Description Qty Unit Price Total
LAP-01 Laptop 1 1000.00 1000.00

Subtotal 1,000.00
VAT (15%) 150.00
Total 1,150.00
"""

