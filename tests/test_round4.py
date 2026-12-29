"""Round 4: bugs found by a review of 0.3.0."""

from __future__ import annotations

from pathlib import Path

import pytest

from invoice_extractor.reader import FileTooLarge, read_document


@pytest.mark.parametrize(
    ("size", "limit", "message"),
    [
        # Both used to print as "0.0 MB", and the next as "2.0 MB" twice.
        (40, 10, "the file is 40 bytes; the limit is 10 bytes"),
        (2_000_001, 2_000_000, "the file is 2,000,001 bytes; the limit is 2,000,000 bytes"),
        (3_100_000, 2_000_000, "the file is 3.1 MB; the limit is 2.0 MB"),
    ],
)
def test_size_message_never_shows_the_same_figure_twice(tmp_path: Path, size: int, limit: int, message: str) -> None:
    path = tmp_path / "big.txt"
    path.write_bytes(b"x" * size)
    with pytest.raises(FileTooLarge) as raised:
        read_document(path, max_bytes=limit)
    assert str(raised.value) == message


# --- what the second held-out set exposed ----------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Total credit EUR                 2.152,12", "EUR"),
        ("Amount to pay NOK               21 771,25", "NOK"),
        ("Total to pay: CHF 1'200.00", "CHF"),
        # Still not a currency: no amount follows, or the words are not a totals label.
        ("Total paid by RON SMITH 500.00", None),
        ("Fees for CAD drafting        500.00", None),
        ("Item with a total of four ALL 500.00", None),
    ],
)
def test_code_after_a_totals_label_of_several_words(text: str, expected: str | None) -> None:
    from invoice_extractor.amounts import detect_currency

    assert detect_currency(text) == expected


@pytest.mark.parametrize("label", ["Amount to pay", "Amount to be paid", "AMOUNT TO PAY NOK"])
def test_amount_to_pay_is_the_total(label: str) -> None:
    from .helpers import extract

    invoice = extract(
        "Description   Qty   Unit price   Amount\nGear oil   2   50,00   100,00\n\n"
        f"Net amount     100,00\nVAT 25 %      25,00\n{label}    125,00\n"
    )
    assert str(invoice.total) == "125.00"
    assert not any("total" in warning for warning in invoice.warnings)


def test_a_plain_total_still_wins_over_amount_to_pay() -> None:
    from .helpers import extract

    invoice = extract(
        "Description   Qty   Unit price   Amount\nGear oil   2   50.00   100.00\n\n"
        "Total   $100.00\nDeposit received   $40.00\nAmount to pay   $60.00\n"
    )
    assert str(invoice.total) == "100.00"
