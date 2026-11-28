"""
governance.py — AI Governance Gateway (ограничения AI и согласование).

Это «шлагбаум» между финансовыми данными и AI API. Запрос к AI отправляется, только если
пройдены ВСЕ проверки:

  G1  Финансовый анализ выполнен Python-движком (AI не считает цифры)
  G2  Использование AI включено в политике компании
  G3  Роль пользователя имеет право запрашивать AI-отчёт
  G4  Пользователь подтвердил отправку обезличенной сводки
  G5  В данных нет персональной информации (ID сотрудников, e-mail, телефоны, ИИН, номера чеков)
  G6  Размер запроса не превышает лимит

В AI уходит только агрегированная (обезличенная) сводка: KPI, количество срабатываний правил,
итоги по департаментам и категориям. Группы меньше min_group_size скрываются,
чтобы по ним нельзя было вычислить конкретного сотрудника.

После ответа AI:
  - отчёт помечается как DRAFT (черновик);
  - все числа в тексте сверяются с исходной сводкой (защита от «галлюцинаций»);
  - финальное решение принимает человек с ролью Finance Manager / Internal Control.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import pandas as pd

from analytics import category_summary, department_summary, monthly_trend, rule_summary, status_distribution, \
    risk_distribution

# Шаблоны персональных / идентифицирующих данных
PII_PATTERNS = {
    "e-mail address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "phone number": re.compile(r"(?:\+7|8)[\s\-()]*\d{3}[\s\-()]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}"),
    "IIN / 12-digit ID": re.compile(r"(?<!\d)\d{12}(?!\d)"),
    "employee ID": re.compile(r"\bEMP\d+\b", re.IGNORECASE),
    "transaction ID": re.compile(r"\bTXN-\d+\b", re.IGNORECASE),
    "receipt number": re.compile(r"\bR-\d{3,}\b"),
}


@dataclass
class GovernanceCheck:
    code: str
    name: str
    passed: bool
    message: str


@dataclass
class GovernanceDecision:
    approved: bool
    checks: list[GovernanceCheck] = field(default_factory=list)
    payload: dict | None = None

    @property
    def failed(self) -> list[GovernanceCheck]:
        return [c for c in self.checks if not c.passed]


def _round(v, nd=0):
    return round(float(v), nd) if nd else int(round(float(v)))


def build_ai_payload(df: pd.DataFrame, kpis: dict, policy: dict) -> dict:
    """Готовит ОБЕЗЛИЧЕННУЮ агрегированную сводку для AI. Транзакции и ID сотрудников не включаются."""
    gov = policy["governance"]
    k = gov.get("min_group_size", 3)

    rules = rule_summary(df, policy)
    rules = rules[rules["Triggered"] > 0]
    depts = department_summary(df, policy)
    small = depts[depts["Transactions"] < k]
    depts = depts[depts["Transactions"] >= k]
    cats = category_summary(df, policy)
    cats = cats[cats["Transactions"] >= k]
    months = monthly_trend(df, policy)

    return {
        "report_context": {
            "company": policy.get("company", "Demo company"),
            "period": f"{kpis['period_start']} to {kpis['period_end']}",
            "base_currency": policy.get("base_currency", "KZT"),
            "policy_version": policy.get("version", ""),
            "data_note": "Aggregated, anonymised summary. All figures were calculated by the deterministic "
                         "Python compliance engine. Identified risk is not equal to confirmed losses.",
        },
        "kpis": {
            "total_transactions": kpis["total_transactions"],
            "compliant_transactions": kpis["compliant_transactions"],
            "requires_review_transactions": kpis["review_transactions"],
            "violation_transactions": kpis["violation_transactions"],
            "compliance_rate_pct": _round(kpis["compliance_rate"] * 100, 1),
            "violation_rate_pct": _round(kpis["violation_rate"] * 100, 1),
            "total_expenses_kzt": _round(kpis["total_expenses"]),
            "flagged_expenses_kzt": _round(kpis["flagged_expenses"]),
            "flagged_expense_ratio_pct": _round(kpis["flagged_expense_ratio"] * 100, 1),
            "total_overspending_kzt": _round(kpis["total_overspending"]),
            "potential_duplicate_exposure_kzt": _round(kpis["potential_duplicate_exposure"]),
            "expenses_pending_approval_kzt": _round(kpis["expenses_pending_approval"]),
            "prohibited_expenses_kzt": _round(kpis["prohibited_expenses"]),
            "non_kzt_transactions_for_manual_review": kpis["non_base_currency_transactions"],
        },
        "status_counts": {r["Status"]: int(r["Transactions"]) for _, r in status_distribution(df).iterrows()},
        "risk_distribution": {r["Risk_Level"]: int(r["Transactions"]) for _, r in risk_distribution(df).iterrows()},
        "rule_triggers": [
            {"rule": r["Rule"], "name": r["Description"], "risk": r["Risk"], "action": r["Action"],
             "count": int(r["Triggered"]), "amount_kzt": _round(r["Amount_KZT"])}
            for _, r in rules.iterrows()
        ],
        "departments": [
            {"department": r["Department"], "transactions": int(r["Transactions"]),
             "total_kzt": _round(r["Total_KZT"]), "flagged_kzt": _round(r["Flagged_KZT"]),
             "flagged_ratio_pct": _round(r["Flagged_Ratio"] * 100, 1)}
            for _, r in depts.iterrows()
        ],
        "categories": [
            {"category": r["Category"], "transactions": int(r["Transactions"]), "total_kzt": _round(r["Total_KZT"]),
             "flagged_kzt": _round(r["Flagged_KZT"])}
            for _, r in cats.iterrows()
        ],
        "monthly": [
            {"month": r["Month"], "total_kzt": _round(r["Total_KZT"]), "flagged_kzt": _round(r["Flagged_KZT"])}
            for _, r in months.iterrows()
        ],
        "suppressed_small_groups": int(len(small)),
        "policy_limits_kzt": {c: v["limit"] for c, v in policy["categories"].items()},
    }


def scan_for_pii(payload: dict | str, policy: dict | None = None) -> list[str]:
    """Ищет персональные данные в тексте запроса. Возвращает список найденных типов."""
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    findings = [label for label, pattern in PII_PATTERNS.items() if pattern.search(text)]
    if policy and not isinstance(payload, str):
        forbidden = set(policy["governance"].get("excluded_fields", []))
        def walk(obj):
            if isinstance(obj, dict):
                for key, val in obj.items():
                    if key in forbidden:
                        findings.append(f"excluded field '{key}'")
                    walk(val)
            elif isinstance(obj, list):
                for item in obj:
                    walk(item)
        walk(payload)
    return findings


def authorize_ai_request(role: str, consent: bool, analysis_done: bool, payload: dict | None,
                         policy: dict) -> GovernanceDecision:
    """Проверяет все условия Governance Gateway и решает, можно ли обращаться к AI."""
    gov = policy["governance"]
    checks: list[GovernanceCheck] = []

    checks.append(GovernanceCheck("G1", "Financial calculations completed without AI", analysis_done,
                                  "Compliance engine results available." if analysis_done
                                  else "Run the compliance analysis first."))
    ai_on = bool(gov.get("ai_enabled", True))
    checks.append(GovernanceCheck("G2", "AI usage enabled by policy", ai_on,
                                  "AI module is enabled in policy.json." if ai_on
                                  else "AI module is disabled in policy.json."))
    role_ok = role in gov.get("authorized_ai_roles", [])
    checks.append(GovernanceCheck("G3", "User role authorised", role_ok,
                                  f"Role '{role}' may request AI reports." if role_ok
                                  else f"Role '{role}' is not authorised. Allowed: "
                                       + ", ".join(gov.get("authorized_ai_roles", []))))
    checks.append(GovernanceCheck("G4", "Data-sharing consent confirmed", bool(consent),
                                  "User confirmed sending the anonymised summary." if consent
                                  else "Consent checkbox is not ticked."))

    payload_text = json.dumps(payload or {}, ensure_ascii=False)
    pii = scan_for_pii(payload or {}, policy) if payload else []
    checks.append(GovernanceCheck("G5", "Personal data excluded", payload is not None and not pii,
                                  "No personal identifiers found in the AI payload." if payload is not None and not pii
                                  else ("Personal data detected: " + ", ".join(pii) if pii else "No payload prepared.")))
    max_chars = int(gov.get("max_payload_chars", 15000))
    size_ok = len(payload_text) <= max_chars
    checks.append(GovernanceCheck("G6", "Payload size within limit", size_ok,
                                  f"{len(payload_text):,} of {max_chars:,} characters."))

    approved = all(c.passed for c in checks)
    return GovernanceDecision(approved=approved, checks=checks, payload=payload if approved else None)


def can_approve(role: str, policy: dict) -> bool:
    return role in policy["governance"].get("authorized_approver_roles", [])


# ----------------------------------------------------------------------------
# Контроль ответа AI: все ли числа в отчёте взяты из исходной сводки
# ----------------------------------------------------------------------------
_NUMBER_RE = re.compile(
    r"(?<![\w.\-])(\d{1,3}(?:[ \u00a0\u202f,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s?(%?)"
)


def _parse_number(raw: str) -> float | None:
    s = raw.replace("\u00a0", " ").replace("\u202f", " ")
    m = re.fullmatch(r"(\d{1,3}(?:[ ,]\d{3})+)([.,]\d+)?", s)
    if m:
        # группы тысяч: '5 450 000', '5,450,000', '5 450 000,5'
        s = re.sub(r"[ ,]", "", m.group(1)) + (m.group(2) or "").replace(",", ".")
    else:
        s = s.replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _collect_numbers(obj, acc: set):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        acc.add(float(obj))
    elif isinstance(obj, str):
        for m in _NUMBER_RE.finditer(obj):
            v = _parse_number(m.group(1))
            if v is not None:
                acc.add(v)
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_numbers(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            _collect_numbers(v, acc)


def verify_report_figures(report: str, payload: dict) -> dict:
    """
    Находит в тексте AI числа ≥ 100 и проценты и проверяет, есть ли они в исходной сводке.
    Числа, которых нет в сводке, помечаются как «непроверенные» — их должен проверить человек.
    """
    known: set[float] = set()
    _collect_numbers(payload, known)
    checked, unverified = [], []
    for m in _NUMBER_RE.finditer(report):
        raw, pct = m.group(1), m.group(2)
        value = _parse_number(raw)
        if value is None or (value < 100 and not pct):
            continue
        if 1900 <= value <= 2100 and not pct and "." not in raw and "," not in raw:
            continue  # годы
        ok = any(abs(value - k) <= max(1.0, abs(k) * 0.005) for k in known)
        if not ok and not pct and value >= 1000:
            # допускаем округление до тысяч / миллионов
            ok = any(k >= 1000 and abs(value - k) <= abs(k) * 0.01 for k in known)
        label = raw + ("%" if pct else "")
        checked.append(label)
        if not ok:
            unverified.append(label)
    return {"checked": len(checked), "unverified": sorted(set(unverified)),
            "passed": not unverified}
