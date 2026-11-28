"""
compliance.py — Rule-Based Compliance Engine (проверка корпоративных расходов).

Каждая операция сравнивается с корпоративной политикой из policy.json.
Правила R01–R13 — обычная логика Python, БЕЗ участия AI.

Результат для каждой операции:
  Policy_Limit     — лимит категории
  Excess_Amount    — сумма превышения (Actual − Limit)
  Excess_Pct       — процент превышения ((Actual − Limit) / Limit)
  Triggered_Rules  — сработавшие правила, например "R02, R03"
  Rule_Details     — понятное объяснение
  Risk_Level       — самый высокий из обнаруженных уровней риска
  Status           — Compliant / Requires Review / Violation

Лимиты меняются в policy.json — код при этом менять не нужно.
"""

from __future__ import annotations

import pandas as pd

# Порядок уровней риска: итоговый риск операции = максимальный из сработавших правил
RISK_ORDER = {"Low": 0, "Review": 1, "Medium": 2, "High": 3, "Critical": 4}
RISK_LABELS = ["Low", "Review", "Medium", "High", "Critical"]

STATUS_COMPLIANT = "Compliant"
STATUS_REVIEW = "Requires Review"
STATUS_VIOLATION = "Violation"


def fmt_kzt(value: float) -> str:
    """15000 -> '15 000 ₸'"""
    if pd.isna(value):
        return "—"
    return f"{value:,.0f}".replace(",", " ") + " ₸"


def _category_lookup(policy: dict) -> dict:
    """Словарь категорий без учёта регистра: 'taxi' -> ('Taxi', {...})."""
    return {name.strip().lower(): (name, cfg) for name, cfg in policy["categories"].items()}


def _find_duplicates(df: pd.DataFrame) -> set:
    """
    R05. Потенциальный дубликат:
      a) тот же сотрудник + тот же номер чека, или
      b) тот же сотрудник + та же дата + категория + сумма.
    Первая операция считается оригиналом, последующие — дубликатами.
    """
    valid = df[(df["Employee_ID"] != "") & df["Amount"].notna() & df["Date"].notna()]
    dup = set()

    with_receipt = valid[valid["Receipt_ID"] != ""]
    mask_a = with_receipt.duplicated(subset=["Employee_ID", "Receipt_ID"], keep="first")
    dup.update(with_receipt.index[mask_a])

    key_b = valid.assign(_day=valid["Date"].dt.normalize(), _cat=valid["Category"].str.lower())
    mask_b = key_b.duplicated(subset=["Employee_ID", "_day", "_cat", "Amount"], keep="first")
    dup.update(key_b.index[mask_b])
    return dup


def _cumulative_breaches(df: pd.DataFrame, category: str, period: str, limit: float, base: str) -> dict:
    """
    R07 / R08. Накопительный лимит по сотруднику за день ('D') или месяц ('M').
    Помечаются операции, на которых накопленная сумма превысила лимит.
    Возвращает {index: (накопленная сумма, ключ периода)}.
    """
    sub = df[
        (df["Category"].str.lower() == category.lower())
        & (df["Currency"] == base)
        & df["Amount"].notna() & (df["Amount"] > 0)
        & df["Date"].notna() & (df["Employee_ID"] != "")
    ].copy()
    if sub.empty:
        return {}
    sub["_period"] = sub["Date"].dt.strftime("%Y-%m-%d" if period == "D" else "%Y-%m")
    sub = sub.sort_values(["Date"], kind="stable")
    sub["_cum"] = sub.groupby(["Employee_ID", "_period"])["Amount"].cumsum()
    breached = sub[sub["_cum"] > limit]
    return {idx: (row["_cum"], row["_period"]) for idx, row in breached.iterrows()}


def run_compliance(df: pd.DataFrame, policy: dict) -> pd.DataFrame:
    """Главная функция: применяет все правила ко всем операциям."""
    df = df.copy()
    rules = policy["rules"]
    general = policy["general_rules"]
    base = policy.get("base_currency", "KZT")
    categories = _category_lookup(policy)
    threshold_pct = float(general["high_risk_overspending_pct"])
    approval_threshold = float(general["large_expense_approval_threshold"])

    def enabled(rule_id: str) -> bool:
        return rules.get(rule_id, {}).get("enabled", True)

    # Групповые правила считаются заранее
    duplicates = _find_duplicates(df) if enabled("R05") else set()
    daily_meals = (_cumulative_breaches(df, "Meals", "D", general["daily_meals_limit"], base)
                   if enabled("R07") else {})
    monthly_taxi = (_cumulative_breaches(df, "Taxi", "M", general["monthly_taxi_limit_per_employee"], base)
                    if enabled("R08") else {})

    out = {k: [] for k in ["Policy_Limit", "Excess_Amount", "Excess_Pct", "Triggered_Rules",
                           "Rule_Details", "Risk_Level", "Status", "Is_Duplicate"]}

    for idx, row in df.iterrows():
        hits: list[tuple[str, str]] = []      # (rule_id, пояснение)

        def flag(rule_id: str, message: str):
            if enabled(rule_id):
                hits.append((rule_id, message))

        amount = row["Amount"]
        data_issues = str(row.get("Data_Issues", "") or "")
        amount_ok = pd.notna(amount)
        cat_key = str(row["Category"]).strip().lower()
        cat_name, cat_cfg = categories.get(cat_key, (row["Category"], None))
        limit = float("nan")
        excess = 0.0
        excess_pct = float("nan")

        # R12 — некорректные / неполные данные (найдены в validation.py)
        if data_issues:
            flag("R12", f"Data quality: {data_issues}")

        # R13 — валюта не KZT: автоматическую конвертацию не делаем, отправляем на ручную проверку
        is_base = row["Currency"] == base
        if not is_base:
            flag("R13", f"Currency {row['Currency']} — manual conversion to {base} required")

        # R06 — нулевая или отрицательная сумма
        if amount_ok and amount <= 0:
            flag("R06", f"Amount is {fmt_kzt(amount)} (must be positive)")

        if cat_key == "":
            pass  # уже отмечено в R12
        elif cat_cfg is None:
            # R11 — неизвестная категория
            flag("R11", f"Category '{row['Category']}' is not defined in the expense policy")
        elif not cat_cfg["allowed"]:
            # R04 — запрещённая категория
            flag("R04", f"Category '{cat_name}' is prohibited by the expense policy")
            limit = 0.0
            if amount_ok and amount > 0:
                excess = float(amount)
        else:
            limit = float(cat_cfg["limit"])
            # R01 / R02 — превышение лимита категории
            if amount_ok and amount > 0 and is_base and limit > 0 and amount > limit:
                excess = float(amount - limit)
                excess_pct = excess / limit
                text = (f"{cat_name} limit {fmt_kzt(limit)} exceeded by {fmt_kzt(excess)} "
                        f"({excess_pct:.1%})")
                if excess_pct > threshold_pct:
                    flag("R02", text + f" — above {threshold_pct:.0%} threshold")
                else:
                    flag("R01", text)
            elif amount_ok and is_base and limit > 0:
                excess_pct = 0.0
            # R03 — отсутствует обязательный чек
            if cat_cfg.get("receipt_required") and not row["Receipt_Available"]:
                flag("R03", f"Receipt is required for '{cat_name}' but was not provided")

        # R05 — потенциальный дубликат
        is_dup = idx in duplicates
        if is_dup:
            flag("R05", "Same employee submitted the same receipt / same amount, date and category earlier")

        # R07 — дневной лимит на питание
        if idx in daily_meals:
            cum, day = daily_meals[idx]
            flag("R07", f"Meals on {day}: cumulative {fmt_kzt(cum)} > daily limit "
                        f"{fmt_kzt(general['daily_meals_limit'])}")

        # R08 — месячный лимит на такси
        if idx in monthly_taxi:
            cum, month = monthly_taxi[idx]
            flag("R08", f"Taxi in {month}: cumulative {fmt_kzt(cum)} > monthly limit "
                        f"{fmt_kzt(general['monthly_taxi_limit_per_employee'])}")

        # R09 — крупный расход без согласования руководителя
        if amount_ok and is_base and amount >= approval_threshold and not row["Manager_Approval"]:
            flag("R09", f"Expense ≥ {fmt_kzt(approval_threshold)} requires manager approval")

        # R10 — не указана бизнес-цель
        if str(row["Business_Purpose"]).strip() == "":
            flag("R10", "Business purpose is not specified")

        # Итоговый риск = максимальный; статус = Violation, если есть правило с действием Violation
        if hits:
            risk = max((rules[r]["risk"] for r, _ in hits), key=lambda x: RISK_ORDER[x])
            actions = {rules[r]["action"] for r, _ in hits}
            status = STATUS_VIOLATION if "Violation" in actions else STATUS_REVIEW
        else:
            risk, status = "Low", STATUS_COMPLIANT

        out["Policy_Limit"].append(limit)
        out["Excess_Amount"].append(excess)
        out["Excess_Pct"].append(excess_pct)
        out["Triggered_Rules"].append(", ".join(r for r, _ in hits))
        out["Rule_Details"].append(" | ".join(f"{r}: {m}" for r, m in hits))
        out["Risk_Level"].append(risk)
        out["Status"].append(status)
        out["Is_Duplicate"].append(is_dup)

    for col, values in out.items():
        df[col] = values
    return df


def check_single_expense(category: str, amount: float, receipt: bool, approval: bool,
                         purpose: bool, policy: dict, currency: str = "KZT") -> pd.Series:
    """Используется в симуляторе: проверяет одну операцию тем же движком."""
    one = pd.DataFrame([{
        "Transaction_ID": "SIM-1", "Employee_ID": "SIM", "Department": "Simulator",
        "Date": pd.Timestamp("2026-01-15"), "Category": category, "Amount": float(amount),
        "Currency": currency, "Receipt_Available": receipt, "Receipt_ID": "SIM-R1",
        "Business_Purpose": "Simulation" if purpose else "", "Manager_Approval": approval,
        "Data_Issues": "",
    }])
    return run_compliance(one, policy).iloc[0]
