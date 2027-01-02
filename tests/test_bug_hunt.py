"""Bugs found by a review of 0.5.7, each beside the cases near it that have to stay as they are."""

from __future__ import annotations

from datetime import date
from time import perf_counter

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.amounts import TOTAL_LABELS
from invoice_extractor.models import Invoice

from .conftest import TODAY

COLUMNS = "Description          Qty   Unit Price   Amount"
SURVEY = "Site survey          1     $300.00      $300.00"
PLAIN = SURVEY.replace("$", "")
POUNDS = SURVEY.replace("$", "\u00a3")
GAP = " " * 34


def invoice(end: str, rows: str = SURVEY, columns: str = COLUMNS, above: str = "", title: str = "INVOICE") -> Invoice:
    found = extract_invoice(
        f"Northgate Studio\n8 Mill Lane\n\n{title}\nInvoice No: N-7\nDate: 2026-12-01\n{above}\nBill To:\nOrchard Ltd\n\n"
        f"{columns}\n{rows}\n\n{end}\n",
        today=TODAY,
    )
    assert ("currency not found" in found.warnings) is (found.currency is None)
    return found


# --- goods with a code in their name ----------------------------------------------------


@pytest.mark.parametrize(
    "row",
    ["CAD modelling        2     $100.00      $200.00", "CAD modelling        2     100.00       200.00",
     "2 CAD modelling      2     $100.00      $200.00", "Phase 2 CAD plans    2     $100.00      $200.00",
     "CAD 3D modelling     2     $100.00      $200.00", "RON SMITH visit      2     $100.00      $200.00"],
)  # fmt: skip
def test_goods_named_like_a_currency_in_any_row(row: str) -> None:
    assert invoice("Total   $500.00", f"{SURVEY}\n{row}").currency == "USD"
    assert invoice("Total   $500.00", f"{row}\n{SURVEY}").currency == "USD"
    assert invoice("Total   \u00a3500.00", f"{POUNDS}\n{row}".replace("$", "\u00a3")).currency == "GBP"
    assert invoice("Total   500.00", f"{PLAIN}\n{row}".replace("$", "")).currency is None


def test_rows_in_canadian_dollars_still_count() -> None:
    rows = "Site 1 CAD 100.00 CAD 100.00\nCAD drafting 5 CAD 80.00 CAD 400.00"
    assert invoice("Total $500.00", rows, "Description Qty Rate Amount").currency == "CAD"
    assert invoice("Total $500.00", "Site   1   100.00 CAD   100.00 CAD").currency == "CAD"


def test_a_code_below_a_number_is_not_its_currency() -> None:
    text = "Acme Ltd\nInvoice No: 1\nDate: 2026-12-01\nBill To:\nAccount 4711\nRON SMITH\n\nItem   Amount\nVisit   100.00\n\nTotal   100.00\n"
    assert extract_invoice(text, today=TODAY).currency is None


# --- which dollars ----------------------------------------------------------------------


@pytest.mark.parametrize(("sign", "currency"), [("A$", "AUD"), ("C$", "CAD"), ("NZ$", "NZD"), ("AUD ", "AUD"), ("$", "USD")])
def test_the_rows_say_which_dollars_the_totals_are(sign: str, currency: str) -> None:
    found = invoice("Subtotal  $300.00\nGST 10%   $30.00\nTotal     $330.00", SURVEY.replace("$", sign))
    assert (found.currency, str(found.total)) == (currency, "330.00")


@pytest.mark.parametrize(
    "row",
    ["Hotel Sydney A$200.00   1   $130.00   $130.00", "Gate   1   A$200.00   A$200.00", "Gate   1   A$200.00   $130.00",
     "Gate   1   CAD 200.00   CAD 200.00", "Hotel, CAD 200.00   1   $130.00   $130.00"],
)  # fmt: skip
def test_one_item_in_other_dollars_on_a_us_invoice(row: str) -> None:
    assert invoice("Total $500.00", f"{SURVEY}\n{row}").currency == "USD"


def test_other_dollars_in_a_description_or_in_one_row_only() -> None:
    assert invoice("Total $430.00", f"{PLAIN}\nHotel Sydney A$200.00   1   130.00   130.00").currency == "USD"
    assert invoice("Total $500.00", f"{PLAIN}\nGate   1   A$200.00   A$200.00").currency is None


def test_the_subtotal_names_the_dollars() -> None:
    assert invoice("Subtotal C$300.00\nTotal $300.00", PLAIN).currency == "CAD"
    assert invoice("Total $300.00\nTotal AU$450.00", PLAIN).currency is None


@pytest.mark.parametrize(
    ("total", "currency"),
    [
        ("Total: $300.00 (CAD)", "CAD"),
        ("Total: $300.00(CAD)", "CAD"),
        ("Total: $300.00 (in CAD)", "CAD"),
        ("Total: 300.00 [EUR]", "EUR"),
        ("Total: $300.00 (CAD 300.00)", "CAD"),
        ("Total: $300.00", "USD"),
        ("Total (CAD): $300.00", "CAD"),
    ],
)
def test_a_code_in_brackets_after_the_total(total: str, currency: str) -> None:
    found = invoice(total)
    assert (found.currency, str(found.total)) == (currency, "300.00")


def test_a_code_in_brackets_after_a_number_of_goods() -> None:
    assert invoice("Total: $300.00", "Drawing 5 (CAD)     1     $300.00      $300.00").currency == "USD"


# --- what the invoice states ------------------------------------------------------------


@pytest.mark.parametrize(
    "columns",
    ["Description   Qty   Unit Price   Amount AUD", "Description   Qty   Unit Price   AUD Amount",
     "Description   Qty   Price AUD   Total AUD", "Description   Qty   Unit Price   Amount (AUD)",
     "Description   Qty   Unit Price   Amount A$", "Description Qty Rate Amount AUD"],
)  # fmt: skip
def test_the_currency_in_the_header_of_the_table(columns: str) -> None:
    assert invoice("Total   $300.00", columns=columns).currency == "AUD"
    assert invoice("Total   300.00", PLAIN, columns).currency == "AUD"
    assert invoice("Total   \u00a3300.00", PLAIN, columns).currency == "GBP"


def test_two_currencies_in_the_header_of_the_table() -> None:
    assert invoice("Total   300.00", PLAIN, "Description   Qty   Price USD   Amount CAD").currency is None


RECHARGED = "Figma licence USD 60.00   1   48.00   48.00\nSlack USD 25.00   1   20.00   20.00"


def test_amounts_in_descriptions_do_not_decide() -> None:
    assert invoice("Total   68.00\n\nAll amounts in GBP", RECHARGED).currency == "GBP"
    assert invoice("Total   68.00", RECHARGED, above="Prices in GBP").currency == "GBP"
    assert invoice("Total   68.00", RECHARGED).currency is None


@pytest.mark.parametrize(
    "remark",
    ["Payment accepted in EUR", "Charges are also accepted in CAD", "We accept USD, CAD, EUR and GBP", "USD 300.00 accepted",
     "USD 400.00 or EUR 350.00 by card"],
)  # fmt: skip
def test_what_is_accepted_is_not_the_currency(remark: str) -> None:
    assert invoice(f"Total   \u00a3300.00\n{remark}", POUNDS).currency == "GBP"
    assert invoice(f"Total   300.00\n{remark}", PLAIN).currency is None


def test_amounts_and_statement_that_contradict_each_other() -> None:
    assert invoice("Total   300.00\nAll amounts in EUR", POUNDS).currency is None
    assert invoice("Total   300.00\nAmounts in EUR, prices in GBP", PLAIN).currency is None


@pytest.mark.parametrize("label", ["Currency:", "Invoice currency:", "Invoice currency is", "Currency code:", "Currency"])
def test_a_line_that_states_the_currency(label: str) -> None:
    assert invoice("Total   $300.00", above=f"{label} CAD").currency == "CAD"
    assert invoice("Total   300.00", PLAIN, above=f"{label} EUR").currency == "EUR"
    assert invoice(f"Total   300.00\n{label} EUR", PLAIN).currency == "EUR"
    assert invoice("Total   300.00", PLAIN, above=f"Bank account 4711      {label} EUR").currency == "EUR"


@pytest.mark.parametrize(
    ("line", "currency"),
    [("All prices in Australian dollars", "AUD"), ("All amounts are in Canadian dollars", "CAD"), ("Prices in US dollars", "USD"),
     ("PRICES IN AUSTRALIAN DOLLARS", "AUD"), ("All prices in CAN$", "CAD"), ("All prices in CDN$", "CAD"), ("Amounts are quoted in A$.", "AUD"),
     ("Currency: Canadian dollars", "CAD"), ("Currency: CDN$", "CAD")],
)  # fmt: skip
def test_a_currency_stated_by_its_name(line: str, currency: str) -> None:
    assert invoice("Total   $300.00", above=line).currency == currency
    assert invoice(f"Total   $300.00\n{line}").currency == currency
    assert invoice(f"Total   300.00\n{line}", PLAIN).currency == currency
    assert invoice(f"Total   \u00a3300.00\n{line}", POUNDS).currency == "GBP"


@pytest.mark.parametrize(
    ("name", "currency"),
    [("euros", "EUR"), ("Euro", "EUR"), ("pounds sterling", "GBP"), ("Swiss francs", "CHF"), ("Indian rupees", "INR"), ("the Euro", "EUR")],
)
def test_other_names_of_currencies(name: str, currency: str) -> None:
    assert invoice(f"Total   300.00\nAll prices in {name}", PLAIN).currency == currency


@pytest.mark.parametrize("sign", ["CAN$", "CDN$", "CAN $"])
def test_more_signs_of_canadian_dollars(sign: str) -> None:
    assert invoice(f"Total {sign}300.00").currency == "CAD"
    assert invoice("Total $300.00", SURVEY.replace("$", sign)).currency == "CAD"


@pytest.mark.parametrize(
    "line",
    ["We accept Australian dollars", "Payment accepted in Australian dollars", "Prices in Australian dollars on request",
     "Fees for payments in Australian dollars: 3%", "You can pay in Canadian dollars"],
)  # fmt: skip
def test_names_of_currencies_that_state_nothing(line: str) -> None:
    assert invoice(f"Total   $300.00\n{line}").currency == "USD"
    assert invoice(f"Total   300.00\n{line}", PLAIN).currency is None


@pytest.mark.parametrize(
    "line", ["Account currency: EUR", "Bank account currency: EUR", "Foreign currency: USD payments add 3%", "Bank details\nCurrency: EUR"]
)
def test_the_currency_of_an_account_is_not_that_of_the_invoice(line: str) -> None:
    assert invoice(f"Total   \u00a3300.00\n\n{line}", POUNDS).currency == "GBP"


def test_the_currency_of_an_account_leaves_a_bare_sign_open() -> None:
    assert invoice("Total   $300.00\n\nAccount currency: CAD").currency is None
    assert invoice("Total   300.00\n\nAccount currency: EUR", PLAIN).currency is None


# --- totals -----------------------------------------------------------------------------


@pytest.mark.parametrize("label", ["Net payable", "Amount to be paid", "Amount payable", "Balance due", "Total due", "Grand total"])
def test_every_label_of_the_total_decides_the_currency(label: str) -> None:
    found = invoice(f"{label} AED 300.00\nUSD 81.69 accepted\nWire fee USD 20.00", PLAIN)
    assert (found.currency, str(found.total)) == ("AED", "300.00")


def test_the_labels_of_the_total_have_one_list() -> None:
    from invoice_extractor.totals import _TOTAL_LABELS

    assert [pattern.pattern for pattern in _TOTAL_LABELS] == [rf"^\s*{label}" for label in TOTAL_LABELS]


@pytest.mark.parametrize(
    ("total", "currency"),
    [
        ("Total CAD 300.00 (approx. USD 219.00)", "CAD"),
        ("Total CAD 300.00 approx. USD 219.00", "CAD"),
        ("Total CAD 300.00 = USD 219.00", "CAD"),
        ("Total 300.00 CAD (219.00 USD)", "CAD"),
        ("Total \u00a3300.00 (\u20ac345.00)", "GBP"),
        ("Total \u00a3300 (USD 381)", "GBP"),
        ("Total $300.00 (CAD 405.00)", "USD"),
        ("Total AED 300.00 (USD 81.69 accepted)", "AED"),
        ("Total USD 219.00 (approx.)\nTotal CAD 300.00", "CAD"),
    ],
)
def test_the_total_is_the_amount_before_the_conversion(total: str, currency: str) -> None:
    found = invoice(total, PLAIN)
    assert found.total == 300
    assert (found.currency, found.warnings) == (currency, [])


def test_a_conversion_to_us_dollars_says_that_the_total_has_other_dollars() -> None:
    assert invoice("Total $300.00 (USD 219.00)", PLAIN).currency is None
    assert invoice("Total $300.00 (USD 219.00)\nAll amounts in CAD", PLAIN).currency == "CAD"


def test_a_conversion_in_a_tax_line() -> None:
    found = invoice("Subtotal \u20ac300.00\nVAT 20% \u20ac60.00 (\u00a351.60)\nTotal \u20ac360.00 (\u00a3309.60)", PLAIN)
    assert (str(found.tax), str(found.total), found.warnings) == ("60.00", "360.00", [])


@pytest.mark.parametrize("label", ["Total", "Grand total", "Amount due", "Balance due", "Net payable"])
@pytest.mark.parametrize(
    "part",
    ["(includes GST $27.27)", "(including $27.27 GST)", "incl. GST $27.27", ", including GST $27.27", "inclusive of GST $27.27",
     "of which GST $27.27", "(of which $27.27 is GST)", "GST included: $27.27", "(GST included: $27.27)", "GST @ 10% $27.27",
     "(GST @ 10% $27.27)", ", GST 10%: $27.27", "(GST $27.27)", "(includes 10% GST: $27.27)"],
)  # fmt: skip
def test_the_tax_in_the_line_of_the_total_is_a_part_of_it(label: str, part: str) -> None:
    found = invoice(f"{label} $300.00 {part}")
    assert (str(found.total), str(found.tax), found.tax_inclusive, found.warnings) == ("300.00", "27.27", True, [])


def test_the_tax_in_the_line_of_the_total_counts_only_if_the_sums_agree() -> None:
    net = PLAIN.replace("300.00", "250.00")
    found = invoice("Subtotal \u00a3250.00\nTotal \u00a3300.00 (including \u00a350.00 VAT)", net)
    assert (str(found.total), str(found.tax), found.warnings) == ("300.00", "50.00", [])
    found = invoice("Subtotal \u00a3250.00\nVAT 20% \u00a350.00\nTotal \u00a3300.00 (including \u00a350.00 VAT)", net)
    assert (str(found.total), str(found.tax), len(found.taxes), found.warnings) == ("300.00", "50.00", 1, [])
    for part in ("(incl. 10% VAT \u00a350.00)", "(incl. VAT \u00a340.00 and duty \u00a310.00)"):
        found = invoice(f"Total \u00a3300.00 {part}", PLAIN)
        assert (str(found.total), found.tax) == ("300.00", None)
    found = invoice("Total \u00a3300.00 (incl. VAT \u00a350.00)", net.replace("250", "280"))
    assert (str(found.total), found.tax, len(found.warnings)) == ("300.00", None, 1)


@pytest.mark.parametrize(
    "total",
    ["Total (incl. VAT) 300.00", "Total incl. GST 300.00", "Total (3 items) 300.00", "Total   2   300.00", "Total including delivery 300.00",
     "Total 250.00 50.00 300.00", "Total   250.00   50.00   300.00", "Total 250.00 VAT 50.00 300.00", "Total 250.00 incl. VAT 300.00",
     "Total 250.00 (VAT 50.00) 300.00", "Total (incl. VAT 50.00) 300.00", "Total 300.00 (incl. VAT)", "Total 300.00 (includes 2 items)",
     "Total for 400 items incl. VAT 300.00", "Total 2026 incl. VAT 300.00", "Total 300.00 (incl. delivery 20.00)", "Total 300 (incl. VAT 50)"],
)  # fmt: skip
def test_the_total_in_a_line_with_other_numbers(total: str) -> None:
    assert invoice(total, PLAIN).total == 300


@pytest.mark.parametrize("total", ["(300.00) (incl. VAT 50.00)", "(300.00) incl. VAT (50.00)", "-300.00 (including VAT -50.00)", "(250.00)   (50.00)   (300.00)"])
def test_the_total_of_a_credit_note_in_a_line_with_other_numbers(total: str) -> None:
    found = invoice(f"Total   {total}", "Site survey   1   300.00   (300.00)", title="CREDIT NOTE")
    assert str(found.total) == "-300.00"


@pytest.mark.parametrize(
    "total", ["Total (3 items) \u00a3300.00", "Total (incl. VAT) \u00a3300.00", "Total \u00a3300.00 (3 items)", "Total (approx.) \u00a3300.00"]
)
def test_other_brackets_in_the_line_of_the_total(total: str) -> None:
    found = invoice(total, PLAIN)
    assert (found.currency, str(found.total)) == ("GBP", "300.00")


@pytest.mark.parametrize("total", ["(300.00)", "(\u00a3300.00)", "GBP (300.00)", "(\u00a3300.00) (\u20ac345.00)"])
def test_negative_amounts_in_brackets_on_a_credit_note(total: str) -> None:
    found = invoice(f"Total   {total}", "Site survey   1   300.00   (300.00)", title="CREDIT NOTE")
    assert (found.document_type, str(found.total)) == ("credit_note", "-300.00")
    assert found.currency == (None if total == "(300.00)" else "GBP")


def test_a_line_full_of_brackets_stays_cheap() -> None:
    started = perf_counter()
    extract_invoice("\n".join(["Total " + "(1.00" * 190] * 50 + ["Total " + "$1 (CAD 2) " * 90] * 50), today=TODAY)
    assert perf_counter() - started < 60


# --- the vendor and addresses -----------------------------------------------------------

REST = f"Date: 2026-12-01\n\nBill To:\nOrchard Ltd\n5 Dock Road\n\n{COLUMNS}\n{SURVEY}\n\nTotal   $300.00\n"
NAMES = ["Park Road Dental", "Unit 4 Studios", "Lane & Sons", "221B Design", "3M Company", "99 Staffing", "42nd Street Deli",
         "1800 Flowers", "4 Seasons Hotel", "Suite Dreams", "Level 3 Communications", "2020 Vision", "Wall Street Ltd",
         "12 High Street Studios", "Studio 54", "The Court House", "Acme Ltd, 12 High Street", "Suite 100 Ltd"]  # fmt: skip


def vendor(header: str) -> str | None:
    found = extract_invoice(f"{header}\n{REST}", today=TODAY)
    assert ("vendor not found" in found.warnings) is (found.vendor is None)
    return found.vendor


@pytest.mark.parametrize("title", ["INVOICE No. 10", "INVOICE INV-7", "TAX INVOICE #10", "Invoice No: 10"])
def test_the_vendor_beside_a_title_with_the_number(title: str) -> None:
    assert vendor(f"{title:<34}Brook Farm Shop\n{GAP}12 High Street\n") == "Brook Farm Shop"
    assert vendor(f"{title:<34}Brook Farm Shop\n{GAP}Fruit and veg\n{GAP}Unit 4, Dock Road\n") == "Brook Farm Shop"
    assert vendor(f"{title:<34}Page 1\n{GAP}12 High Street\n") is None
    assert vendor(f"{title:<34}Page 1 of 2\nBrook Farm Shop\n12 High Street\n") == "Brook Farm Shop"
    assert vendor(f"{title:<34}12 High Street\n{GAP}Leeds\nBrook Farm Shop\n") == "Brook Farm Shop"


def test_the_customer_beside_a_title_with_the_number() -> None:
    assert vendor(f"{'INVOICE No. 10':<34}Orchard Ltd\n{GAP}5 Dock Road\nBrook Farm Shop\n12 High Street\n") == "Brook Farm Shop"


@pytest.mark.parametrize("name", NAMES)
def test_names_that_look_like_an_address(name: str) -> None:
    assert vendor(f"{name}\n14 Mill Lane\nInvoice No: 10") == name
    assert vendor(f"INVOICE\n{name}\n14 Mill Lane\nInvoice No: 10") == name
    assert vendor(f"INVOICE\nFrom: {name}\n14 Mill Lane\nInvoice No: 10") == name
    if not name[0].isdigit():
        assert vendor(f"Thank you for your order!\n{name}\n14 Mill Lane\nInvoice No: 10") == name
        assert vendor(f"{'INVOICE No. 10':<34}{name}\n{GAP}14 Mill Lane\n") == name


ADDRESSES = ["12 High Street", "12-14 High Street, Leeds", "120 Oak Street, Austin, TX 78701", "Unit 4, Dock Road", "Unit 4 Dock Road",
             "Suite 200", "First Floor, Mill House", "PO Box 12", "Whitby YO21 3PU", "Austin, TX 78701", "10115 Berlin"]  # fmt: skip


@pytest.mark.parametrize("address", ADDRESSES)
def test_an_address_is_never_the_vendor(address: str) -> None:
    for above in ("INVOICE No. 10\n", "INVOICE\nInvoice No: 10\n", "INVOICE\nFrom: ", "", "Welcome to Harbour Lodge\n"):
        assert vendor(f"{above}{address}\nInvoice No: 10") is None
    assert vendor(f"{'INVOICE':<34}{address}\nBrook Farm Shop\nInvoice No: 10") == "Brook Farm Shop"


@pytest.mark.parametrize("address", ["Promenade Road, Whitby", "Dock Road"])
def test_a_road_without_a_number_below_a_greeting(address: str) -> None:
    assert vendor(f"Welcome to Harbour Lodge\n{address}\nInvoice No: 10") is None


# --- due dates --------------------------------------------------------------------------

LABELS = ["Payment due", "Due", "Due date", "Payment due date", "Payment is due", "Please pay", "Payable", "Payment", "Balance due"]


@pytest.mark.parametrize("word", ["by", "before", "on or before", "no later than", "not later than", "by:"])
@pytest.mark.parametrize("label", LABELS)
def test_a_due_date_with_a_word_before_it(label: str, word: str) -> None:
    for found in (invoice("Total $300.00", above=f"{label} {word} 20 December 2026"), invoice(f"Total $300.00\n{label} {word} 2026-12-20")):
        assert found.due_date == date(2026, 12, 20)


@pytest.mark.parametrize("line", ["Payment due on", "Please pay on", "Payable on", "Due on", "Payment due", "Due date:", "Due date is", "Payment due by\n"])
def test_more_due_dates(line: str) -> None:
    assert invoice("Total $300.00", above=f"{line} 20 December 2026").due_date == date(2026, 12, 20)


@pytest.mark.parametrize(
    "line",
    ["Discount due by", "2% discount for payment by", "2% off for early payment by", "Save 2% if you pay by",
     "Save 2% if you pay before", "Delivery due before", "Deliver before", "Do not pay before", "Delivery due by", "Delivery is due by", "Goods due no later than",
     "Reminder due on", "Reminder is due by", "Reminder sent on", "Previous balance due by", "Deposit due on or before", "Delivery by"],
)  # fmt: skip
def test_what_else_is_due(line: str) -> None:
    assert invoice("Total $300.00", above=f"{line} 10 December 2026").due_date is None
    found = invoice("Total $300.00", above=f"{line} 10 December 2026\nPayment due by 20 December 2026")
    assert found.due_date == date(2026, 12, 20)


@pytest.mark.parametrize(
    "line", ["Pay before 10 December 2026 and save 2%", "Pay by December 10, 2026 for a 2% discount", "Pay by 10.12.2026 to get 2% off"]
)
def test_the_last_day_of_a_discount(line: str) -> None:
    assert invoice("Total $300.00", above=line).due_date is None
    assert invoice("Total $300.00", above=f"{line}\nPayment due before 20 December 2026").due_date == date(2026, 12, 20)
    assert invoice("Total $300.00", above="Due by 20 December 2026. 2% discount if paid earlier.").due_date == date(2026, 12, 20)


# --- the customer -----------------------------------------------------------------------

HEAD = "Brook Farm Shop\nInvoice No: 10\nDate: 2026-12-01\n"
ITEMS = f"\n{COLUMNS}\n{SURVEY}\n\nTotal   $300.00\n"


def customer(header: str, end: str = "") -> str | None:
    found = extract_invoice(f"{header}{ITEMS}{end}", today=TODAY)
    assert found.vendor == "Brook Farm Shop"
    return found.customer


@pytest.mark.parametrize("label", ["Billing Address:", "Billing Address", "INVOICE ADDRESS", "Invoice address:", "Billing / Shipping Address:"])
def test_the_customer_at_a_billing_address(label: str) -> None:
    assert customer(f"{HEAD}\n{label}\nOrchard Ltd\n5 Dock Road\n") == "Orchard Ltd"
    assert customer(f"{'Brook Farm Shop':<34}{label}\n{'12 High Street':<34}Orchard Ltd\n{'Leeds':<34}5 Dock Road\n\n{HEAD[16:]}") == "Orchard Ltd"
    assert customer(f"{HEAD}\n{label:<34}Shipping Address:\n{'Orchard Ltd':<34}Orchard Warehouse\n") == "Orchard Ltd"


def test_the_billing_address_of_the_vendor() -> None:
    assert customer(f"{HEAD}\nBilling Address:\nBrook Farm Shop\n12 High Street\n") is None
    assert customer(f"{HEAD}\nInvoice Address:\nAccounts Payable\nBrook Farm Shop\n12 High Street\n") is None
    assert customer(f"{HEAD}\nOur billing address:\nBrook Holdings\n12 High Street\n") is None
    assert customer(HEAD, "\nBilling Address:\nBrook Holdings\n12 High Street\n") is None
    for label in ("Customer:", "To:"):
        assert customer(f"{HEAD}\nInvoice Address:\nBrook Holdings\n12 High Street\n\n{label} Orchard Ltd\n") == "Orchard Ltd"


def test_a_billing_address_without_a_name() -> None:
    assert customer(f"{HEAD}\nBilling Address:\nUnit 4, Dock Road\nLeeds\n") is None
    assert customer(f"{HEAD}Billing Address: see page 2\n") is None
