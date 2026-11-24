from datetime import date
from decimal import Decimal

import pytest

from finance_tracker.importer import (
    PARSERS,
    ChaseParser,
    Transaction,
    UnknownFormatError,
    import_csv,
    parse_amount,
)

# Fake data only. Headers match the real Chase / Capital One credit card exports.
CHASE = """Transaction Date,Post Date,Description,Category,Type,Amount,Memo
11/03/2026,11/04/2026,SQ *DUNKIN #3342,Food & Drink,Sale,-4.85,
11/05/2026,11/05/2026,PAYROLL GMU,,Payment,"1,250.00",
"""

CAPITAL_ONE = """Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit
2026-11-03,2026-11-04,1234,CHIPOTLE 0921,Dining,12.40,
2026-11-06,2026-11-06,1234,CAPITAL ONE AUTOPAY,Payment/Credit,,200.00
"""


def write(tmp_path, text, name="statement.csv", encoding="utf-8"):
    path = tmp_path / name
    path.write_text(text, encoding=encoding)
    return path


# --- parse_amount -----------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("-4.85", Decimal("-4.85")),
    ("1,234.56", Decimal("1234.56")),
    ("$12.00", Decimal("12.00")),
    ("(12.34)", Decimal("-12.34")),     # accounting-style negative
    ("  7.5 ", Decimal("7.5")),
])
def test_parse_amount_normalizes_bank_formats(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "abc", "NaN", "Infinity"])
def test_parse_amount_rejects_non_numbers(raw):
    with pytest.raises(ValueError):
        parse_amount(raw)


def test_decimal_avoids_float_rounding():
    assert 0.1 + 0.2 != 0.3                                   # why not float
    assert parse_amount("0.1") + parse_amount("0.2") == Decimal("0.3")


# --- per-bank parsing --------------------------------------------------------

def test_chase_signed_amount_and_us_dates(tmp_path):
    result = import_csv(write(tmp_path, CHASE))
    assert result.errors == []
    assert result.transactions == [
        Transaction(date(2026, 11, 3), "SQ *DUNKIN #3342", Decimal("-4.85")),
        Transaction(date(2026, 11, 5), "PAYROLL GMU", Decimal("1250.00")),
    ]


def test_capital_one_debit_is_negative_credit_is_positive(tmp_path):
    result = import_csv(write(tmp_path, CAPITAL_ONE))
    assert result.errors == []
    assert [t.amount for t in result.transactions] == [Decimal("-12.40"), Decimal("200.00")]
    assert result.transactions[0].date == date(2026, 11, 3)


def test_byte_order_mark_from_excel_is_ignored(tmp_path):
    result = import_csv(write(tmp_path, CHASE, encoding="utf-8-sig"))
    assert len(result.transactions) == 2


# --- picking a parser --------------------------------------------------------

def test_unknown_format_is_rejected(tmp_path):
    with pytest.raises(UnknownFormatError, match="Chase, Capital One"):
        import_csv(write(tmp_path, "Date,Memo,Value\n11/03/2026,x,1.00\n"))


def test_empty_file_is_rejected(tmp_path):
    with pytest.raises(UnknownFormatError):
        import_csv(write(tmp_path, ""))


def test_ambiguous_format_is_rejected(tmp_path):
    class MatchesEverything(ChaseParser):
        name = "Greedy Bank"

        def matches(self, headers):
            return True

    with pytest.raises(UnknownFormatError, match="more than one"):
        import_csv(write(tmp_path, CHASE), parsers=(ChaseParser(), MatchesEverything()))


# --- bad rows: strict (default) vs lenient -----------------------------------

BAD_CHASE = CHASE + "13/45/2026,13/45/2026,BAD DATE,,Sale,-1.00,\n11/07/2026,11/07/2026,BLANK AMOUNT,,Sale,,\n"


def test_strict_imports_nothing_and_reports_every_bad_line(tmp_path):
    result = import_csv(write(tmp_path, BAD_CHASE))
    assert result.transactions == []
    assert [e.line for e in result.errors] == [4, 5]   # header is line 1


def test_lenient_keeps_good_rows_and_reports_bad_ones(tmp_path):
    result = import_csv(write(tmp_path, BAD_CHASE), strict=False)
    assert len(result.transactions) == 2
    assert [e.line for e in result.errors] == [4, 5]


def test_capital_one_row_needs_exactly_one_of_debit_or_credit(tmp_path):
    both = CAPITAL_ONE + "2026-11-07,2026-11-07,1234,ODD,Other,5.00,5.00\n"
    neither = CAPITAL_ONE + "2026-11-07,2026-11-07,1234,ODD,Other,,\n"
    assert len(import_csv(write(tmp_path, both)).errors) == 1
    assert len(import_csv(write(tmp_path, neither, name="b.csv")).errors) == 1


def test_row_with_wrong_number_of_columns_is_an_error(tmp_path):
    result = import_csv(write(tmp_path, CHASE + "11/08/2026,11/08/2026,SHORT ROW\n"))
    assert result.transactions == []
    assert result.errors[0].line == 4


def test_default_parsers_cover_both_banks():
    assert [p.name for p in PARSERS] == ["Chase", "Capital One"]
