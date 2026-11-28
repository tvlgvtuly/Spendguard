"""Тесты проверки исходных данных (validation.py)."""

import io

import pandas as pd

from conftest import ROOT
from validation import load_and_validate, parse_bool, validate_dataframe


def test_missing_required_columns_stops_analysis():
    res = validate_dataframe(pd.DataFrame({"Employee_ID": ["EMP01"], "Amount": [100]}))
    assert not res.is_valid
    assert "Missing required columns" in res.errors[0]


def test_empty_file():
    assert not validate_dataframe(pd.DataFrame()).is_valid


def test_column_aliases_are_recognised():
    raw = pd.DataFrame({"ID": ["E001"], "Employee": ["EMP01"], "Date": ["2026-02-03"],
                        "Category": ["Taxi"], "Amount, KZT": ["8 000"], "Receipt": ["Yes"]})
    res = validate_dataframe(raw)
    assert res.is_valid
    row = res.df.iloc[0]
    assert row["Transaction_ID"] == "E001"
    assert row["Amount"] == 8000.0
    assert bool(row["Receipt_Available"]) is True
    assert row["Currency"] == "KZT"                       # значение по умолчанию


def test_parse_bool_values():
    assert parse_bool("Yes") is True and parse_bool("да") is True and parse_bool(1) is True
    assert parse_bool("No") is False and parse_bool("") is False and parse_bool(None) is False
    assert parse_bool("maybe") is None


def test_row_level_issues_are_recorded():
    raw = pd.DataFrame({"Transaction_ID": ["T1", "T1"], "Employee_ID": ["", "EMP02"],
                        "Date": ["not a date", "2026-02-02"], "Category": ["Taxi", "Taxi"],
                        "Amount": ["abc", "5000"]})
    res = validate_dataframe(raw)
    issues = res.df["Data_Issues"].tolist()
    assert "Employee_ID is missing" in issues[0]
    assert "Date is missing or invalid" in issues[0]
    assert "Amount is missing or not a number" in issues[0]
    assert "not unique" in issues[1]
    assert res.rows_with_issues == 2


def test_sample_dataset_loads():
    res = load_and_validate(str(ROOT / "data" / "sample_expenses.xlsx"))
    assert res.is_valid
    assert res.rows_total == 150


def test_csv_upload():
    csv = "Transaction_ID;Employee_ID;Date;Category;Amount\nT1;EMP01;2026-01-10;Meals;12000\n"
    res = load_and_validate(io.BytesIO(csv.encode("utf-8")), "upload.csv")
    assert res.is_valid and res.df.iloc[0]["Amount"] == 12000


def test_unsupported_format():
    res = load_and_validate(io.BytesIO(b"hello"), "report.pdf")
    assert not res.is_valid
