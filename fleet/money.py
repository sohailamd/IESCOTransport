from decimal import Decimal

MONEY_FIELDS = {"purchase_price", "opening_book_value", "salvage_value", "fuel_cost", "amount", "late_fee_amount"}


def money(value):
    if value is None or value == "":
        return "—"
    return format(Decimal(str(value)), ",.2f").rstrip("0").rstrip(".")


def money_column(header):
    return str(header).lower().replace(" (pkr)", "").replace(" ", "_") in MONEY_FIELDS | {"starting_value", "depreciation", "book_value"}


def display_money_rows(headers, rows):
    return [[money(value) if money_column(header) else value for header, value in zip(headers, row)] for row in rows]


def money_excel_format(value):
    if value is None or value == "":
        return "#,##0"
    decimals = max(0, -Decimal(str(value)).normalize().as_tuple().exponent)
    return "#,##0" + ("." + "0" * decimals if decimals else "")
