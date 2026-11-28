"""Тесты финансовых KPI и экспорта (analytics.py)."""

import io

import pandas as pd
import pytest
from openpyxl import load_workbook

from analytics import compute_kpis, department_summary, export_to_excel, rule_summary
from compliance import run_compliance
from conftest import ROOT, frame, make_tx
from validation import load_and_validate


@pytest.fixture
def small(policy):
    df = frame(
        make_tx(Transaction_ID="T1", Amount=8000, Receipt_ID="A"),                       # ok
        make_tx(Transaction_ID="T2", Category="Hotel", Amount=65000, Receipt_ID="B"),    # R02
        make_tx(Transaction_ID="T3", Category="Alcohol", Amount=20000, Receipt_ID="C"),  # R04
        make_tx(Transaction_ID="T4", Amount=8000, Receipt_ID="A",
                Date=pd.Timestamp("2026-02-09")),                                        # R05 дубликат T1
    )
    return run_compliance(df, policy)


def test_kpis(small, policy):
    k = compute_kpis(small, policy)
    assert k["total_transactions"] == 4
    assert k["compliance_rate"] == pytest.approx(0.25)
    assert k["violation_transactions"] == 2
    assert k["total_expenses"] == 101000
    assert k["flagged_expenses"] == 93000
    assert k["flagged_expense_ratio"] == pytest.approx(93000 / 101000)
    assert k["total_overspending"] == 15000
    assert k["potential_duplicate_exposure"] == 8000
    assert k["prohibited_expenses"] == 20000
    assert k["expenses_pending_approval"] == 65000


def test_rule_summary_counts(small, policy):
    rs = rule_summary(small, policy).set_index("Rule")
    assert rs.loc["R02", "Triggered"] == 1
    assert rs.loc["R04", "Amount_KZT"] == 20000
    assert rs.loc["R07", "Triggered"] == 0


def test_department_summary(small, policy):
    ds = department_summary(small, policy)
    assert ds.iloc[0]["Flagged_KZT"] == 93000


def test_excel_export_has_all_sheets(small, policy):
    wb = load_workbook(io.BytesIO(export_to_excel(small, policy)))
    assert {"Summary", "Compliance_Check", "Flagged", "Rule_Summary", "By_Department", "By_Category"} <= set(wb.sheetnames)
    assert wb["Compliance_Check"].max_row == 5


def test_demo_dataset_matches_project_design(policy):
    """Демо-набор: 150 операций, 126 соответствуют (84%), 14 на проверку, 10 нарушений."""
    df = run_compliance(load_and_validate(str(ROOT / "data" / "sample_expenses.xlsx")).df, policy)
    k = compute_kpis(df, policy)
    assert (k["total_transactions"], k["compliant_transactions"], k["review_transactions"],
            k["violation_transactions"]) == (150, 126, 14, 10)
    assert round(k["compliance_rate"], 2) == 0.84
