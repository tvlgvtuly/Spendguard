"""Тесты правил R01–R13 (compliance.py)."""

import pandas as pd
import pytest

from compliance import STATUS_COMPLIANT, STATUS_REVIEW, STATUS_VIOLATION, check_single_expense, run_compliance
from conftest import frame, make_tx


def check(policy, **kw):
    return run_compliance(frame(make_tx(**kw)), policy).iloc[0]


def test_compliant_expense(policy):
    r = check(policy)
    assert r["Status"] == STATUS_COMPLIANT
    assert r["Risk_Level"] == "Low"
    assert r["Triggered_Rules"] == ""


def test_r01_small_overspending_is_medium(policy):
    r = check(policy, Category="Taxi", Amount=11000)          # +10%
    assert r["Triggered_Rules"] == "R01"
    assert r["Risk_Level"] == "Medium"
    assert r["Excess_Amount"] == 1000


def test_r02_hotel_example_from_project(policy):
    """65 000 при лимите 50 000: превышение 15 000 (30%) -> High, требует согласования."""
    r = check(policy, Category="Hotel", Amount=65000)
    assert r["Excess_Amount"] == 15000
    assert r["Excess_Pct"] == pytest.approx(0.30)
    assert r["Triggered_Rules"] == "R02"
    assert r["Risk_Level"] == "High"
    assert r["Status"] == STATUS_REVIEW


def test_exactly_at_limit_is_compliant(policy):
    assert check(policy, Category="Hotel", Amount=50000)["Status"] == STATUS_COMPLIANT


def test_r03_missing_receipt(policy):
    r = check(policy, Receipt_Available=False, Receipt_ID="")
    assert "R03" in r["Triggered_Rules"]
    assert r["Risk_Level"] == "High"


def test_r04_prohibited_category_is_critical_violation(policy):
    r = check(policy, Category="Alcohol", Amount=25000)
    assert "R04" in r["Triggered_Rules"]
    assert r["Risk_Level"] == "Critical"
    assert r["Status"] == STATUS_VIOLATION


def test_category_matching_is_case_insensitive(policy):
    assert "R04" in check(policy, Category="  alcohol ")["Triggered_Rules"]


def test_r05_duplicate_receipt(policy):
    df = frame(make_tx(Transaction_ID="T1"), make_tx(Transaction_ID="T2", Date=pd.Timestamp("2026-02-05")))
    out = run_compliance(df, policy)
    assert out.iloc[0]["Status"] == STATUS_COMPLIANT          # оригинал
    assert "R05" in out.iloc[1]["Triggered_Rules"]            # повтор
    assert bool(out.iloc[1]["Is_Duplicate"])


def test_r05_duplicate_same_day_amount_category(policy):
    df = frame(make_tx(Transaction_ID="T1", Receipt_ID="R-1"), make_tx(Transaction_ID="T2", Receipt_ID="R-2"))
    assert "R05" in run_compliance(df, policy).iloc[1]["Triggered_Rules"]


@pytest.mark.parametrize("amount", [0, -4500])
def test_r06_zero_or_negative(policy, amount):
    r = check(policy, Amount=amount)
    assert "R06" in r["Triggered_Rules"]
    assert r["Status"] == STATUS_VIOLATION


def test_r07_daily_meals_limit(policy):
    df = frame(make_tx(Transaction_ID="T1", Category="Meals", Amount=14000, Receipt_ID="A"),
               make_tx(Transaction_ID="T2", Category="Meals", Amount=13000, Receipt_ID="B"))
    out = run_compliance(df, policy)
    assert out.iloc[0]["Triggered_Rules"] == ""               # 14 000 — ещё в лимите
    assert "R07" in out.iloc[1]["Triggered_Rules"]            # 27 000 > 25 000


def test_r08_monthly_taxi_limit(policy):
    rows = [make_tx(Transaction_ID=f"T{i}", Amount=9000, Receipt_ID=f"R{i}",
                    Date=pd.Timestamp("2026-02-01") + pd.Timedelta(days=i)) for i in range(12)]
    out = run_compliance(frame(*rows), policy)
    flagged = out[out["Triggered_Rules"].str.contains("R08")]
    assert len(flagged) == 1                                   # 12-я поездка: 108 000 > 100 000
    assert flagged.iloc[0]["Transaction_ID"] == "T11"


def test_r09_large_expense_requires_approval(policy):
    assert "R09" in check(policy, Category="Flight", Amount=120000, Manager_Approval=False)["Triggered_Rules"]
    assert check(policy, Category="Flight", Amount=120000, Manager_Approval=True)["Status"] == STATUS_COMPLIANT


def test_r10_missing_business_purpose(policy):
    assert "R10" in check(policy, Business_Purpose="  ")["Triggered_Rules"]


def test_r11_unknown_category(policy):
    r = check(policy, Category="Gym Membership")
    assert r["Triggered_Rules"] == "R11"
    assert r["Risk_Level"] == "Review"


def test_r12_data_issue(policy):
    r = check(policy, Data_Issues="Employee_ID is missing", Employee_ID="")
    assert "R12" in r["Triggered_Rules"]


def test_r13_foreign_currency_goes_to_manual_review(policy):
    r = check(policy, Category="Flight", Amount=450, Currency="USD")
    assert r["Triggered_Rules"] == "R13"
    assert r["Status"] == STATUS_REVIEW


def test_highest_risk_wins(policy):
    r = check(policy, Category="Alcohol", Amount=25000, Business_Purpose="")   # Critical + Medium
    assert set(r["Triggered_Rules"].split(", ")) == {"R04", "R10"}
    assert r["Risk_Level"] == "Critical"


def test_changing_policy_changes_result_without_code(policy):
    """Преподаватель меняет лимит в policy.json — результат меняется без изменения кода."""
    assert check(policy, Category="Hotel", Amount=65000)["Status"] == STATUS_REVIEW
    policy["categories"]["Hotel"]["limit"] = 70000
    assert check(policy, Category="Hotel", Amount=65000)["Status"] == STATUS_COMPLIANT


def test_disabled_rule_is_not_applied(policy):
    policy["rules"]["R10"]["enabled"] = False
    assert check(policy, Business_Purpose="")["Status"] == STATUS_COMPLIANT


def test_simulator_uses_same_engine(policy):
    r = check_single_expense("Hotel", 65000, True, False, True, policy)
    assert r["Risk_Level"] == "High" and r["Excess_Amount"] == 15000
