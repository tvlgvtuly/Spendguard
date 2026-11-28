"""Тесты AI Governance: обезличивание, права доступа, контроль цифр, офлайн-режим, журнал."""

import json

import pytest

import ai_report
from analytics import compute_kpis
from audit_log import log_event, read_log
from compliance import run_compliance
from conftest import ROOT
from governance import authorize_ai_request, build_ai_payload, can_approve, scan_for_pii, verify_report_figures
from validation import load_and_validate


@pytest.fixture
def analysed(policy):
    df = run_compliance(load_and_validate(str(ROOT / "data" / "sample_expenses.xlsx")).df, policy)
    return df, compute_kpis(df, policy)


@pytest.fixture
def payload(analysed, policy):
    df, k = analysed
    return build_ai_payload(df, k, policy)


def test_payload_contains_no_personal_data(payload, policy):
    text = json.dumps(payload, ensure_ascii=False)
    assert "EMP" not in text and "TXN-" not in text and "R-1" not in text
    assert scan_for_pii(payload, policy) == []


def test_small_groups_are_suppressed(payload):
    # строка без Employee_ID попала в отдел Unknown (1 операция < min_group_size=3)
    assert all(d["transactions"] >= 3 for d in payload["departments"])
    assert payload["suppressed_small_groups"] >= 1


@pytest.mark.parametrize("text,label", [
    ("contact a.ivanova@company.kz", "e-mail address"),
    ("ИИН 990101300123", "IIN / 12-digit ID"),
    ("employee EMP07 overspent", "employee ID"),
    ("call +7 701 123 45 67", "phone number"),
])
def test_pii_scanner_detects(text, label):
    assert label in scan_for_pii(text)


def test_excluded_field_detected(policy):
    assert any("Employee_ID" in f for f in scan_for_pii({"rows": [{"Employee_ID": "x"}]}, policy))


def test_authorised_request_passes(payload, policy):
    d = authorize_ai_request("Finance Manager", True, True, payload, policy)
    assert d.approved and d.payload is payload


def test_unauthorised_role_is_blocked(payload, policy):
    d = authorize_ai_request("Analyst", True, True, payload, policy)
    assert not d.approved and d.payload is None
    assert [c.code for c in d.failed] == ["G3"]


def test_no_consent_is_blocked(payload, policy):
    assert not authorize_ai_request("Internal Control", False, True, payload, policy).approved


def test_ai_disabled_in_policy(payload, policy):
    policy["governance"]["ai_enabled"] = False
    assert "G2" in [c.code for c in authorize_ai_request("Internal Control", True, True, payload, policy).failed]


def test_payload_with_pii_is_blocked(payload, policy):
    payload["note"] = "EMP05 spent too much"
    assert "G5" in [c.code for c in authorize_ai_request("Internal Control", True, True, payload, policy).failed]


def test_approver_roles(policy):
    assert can_approve("Internal Control", policy) and not can_approve("Analyst", policy)


def test_figure_verification(payload):
    total = payload["kpis"]["total_expenses_kzt"]
    good = f"Total spend was {total:,} KZT and compliance {payload['kpis']['compliance_rate_pct']}%".replace(",", " ")
    assert verify_report_figures(good, payload)["passed"]
    bad = verify_report_figures("Estimated losses are 987 654 KZT", payload)
    assert not bad["passed"] and "987 654" in bad["unverified"]


def test_offline_report_without_api_key(payload, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    result = ai_report.generate_report(payload, "English")
    assert result.mode == "offline"
    assert "Executive Summary" in result.text
    assert verify_report_figures(result.text, payload)["passed"]


def test_prompt_has_governance_rules(payload):
    assert "Do not recalculate" in ai_report.SYSTEM_PROMPT
    assert "EMP" not in ai_report.build_user_prompt(payload)


def test_audit_log_roundtrip():
    log_event("TEST_EVENT", "Analyst", "s1", {"x": 1})
    log = read_log()
    assert log.iloc[0]["event"] == "TEST_EVENT" and log.iloc[0]["role"] == "Analyst"
