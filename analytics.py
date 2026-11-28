"""
analytics.py — финансовые расчёты, KPI и экспорт отчёта в Excel.

Все цифры считает Python (pandas). AI эти цифры только интерпретирует.

Важно: выявленный финансовый риск ≠ фактические потери.
Например, операция без чека может оказаться обоснованной после предоставления документов.
"""

from __future__ import annotations

import io

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from compliance import RISK_LABELS, STATUS_COMPLIANT, STATUS_REVIEW, STATUS_VIOLATION


def _has_rule(df: pd.DataFrame, rule_id: str) -> pd.Series:
    return df["Triggered_Rules"].str.contains(rf"\b{rule_id}\b", regex=True)


def _safe_div(a: float, b: float) -> float:
    return float(a) / float(b) if b else 0.0


def base_currency_rows(df: pd.DataFrame, policy: dict) -> pd.DataFrame:
    """Только операции в базовой валюте с корректной положительной суммой — для денежных KPI."""
    base = policy.get("base_currency", "KZT")
    return df[(df["Currency"] == base) & df["Amount"].notna() & (df["Amount"] > 0)]


def compute_kpis(df: pd.DataFrame, policy: dict) -> dict:
    """Ключевые показатели (KPI) для Dashboard и AI-отчёта."""
    money = base_currency_rows(df, policy)
    flagged = money[money["Status"] != STATUS_COMPLIANT]
    total_n = len(df)
    n_compliant = int((df["Status"] == STATUS_COMPLIANT).sum())
    n_review = int((df["Status"] == STATUS_REVIEW).sum())
    n_violation = int((df["Status"] == STATUS_VIOLATION).sum())
    total_expenses = float(money["Amount"].sum())
    flagged_amount = float(flagged["Amount"].sum())

    over = money[_has_rule(money, "R01") | _has_rule(money, "R02")]
    dates = df["Date"].dropna()

    return {
        "total_transactions": total_n,
        "compliant_transactions": n_compliant,
        "review_transactions": n_review,
        "violation_transactions": n_violation,
        "compliance_rate": _safe_div(n_compliant, total_n),
        "review_rate": _safe_div(n_review, total_n),
        "violation_rate": _safe_div(n_violation, total_n),
        "total_expenses": total_expenses,
        "flagged_expenses": flagged_amount,
        "flagged_expense_ratio": _safe_div(flagged_amount, total_expenses),
        "total_overspending": float(over["Excess_Amount"].sum()),
        "potential_duplicate_exposure": float(money.loc[money["Is_Duplicate"], "Amount"].sum()),
        "expenses_pending_approval": float(money.loc[money["Status"] == STATUS_REVIEW, "Amount"].sum()),
        "prohibited_expenses": float(money.loc[_has_rule(money, "R04"), "Amount"].sum()),
        "non_base_currency_transactions": int((df["Currency"] != policy.get("base_currency", "KZT")).sum()),
        "employees": int(df.loc[df["Employee_ID"] != "", "Employee_ID"].nunique()),
        "departments": int(df["Department"].nunique()),
        "period_start": dates.min().strftime("%Y-%m-%d") if not dates.empty else "—",
        "period_end": dates.max().strftime("%Y-%m-%d") if not dates.empty else "—",
    }


def status_distribution(df: pd.DataFrame) -> pd.DataFrame:
    order = [STATUS_COMPLIANT, STATUS_REVIEW, STATUS_VIOLATION]
    counts = df["Status"].value_counts().reindex(order, fill_value=0)
    return pd.DataFrame({"Status": order, "Transactions": counts.values})


def risk_distribution(df: pd.DataFrame) -> pd.DataFrame:
    counts = df["Risk_Level"].value_counts().reindex(RISK_LABELS, fill_value=0)
    out = pd.DataFrame({"Risk_Level": RISK_LABELS, "Transactions": counts.values})
    out["Risk_Level"] = out["Risk_Level"].replace({"Low": "Compliant"})
    out["Share"] = out["Transactions"] / max(len(df), 1)
    return out


def rule_summary(df: pd.DataFrame, policy: dict) -> pd.DataFrame:
    """Сколько раз сработало каждое правило и на какую сумму."""
    money_mask = (df["Currency"] == policy.get("base_currency", "KZT")) & df["Amount"].notna() & (df["Amount"] > 0)
    rows = []
    for rule_id, cfg in policy["rules"].items():
        mask = _has_rule(df, rule_id)
        rows.append({
            "Rule": rule_id,
            "Description": cfg["name"],
            "Описание": cfg.get("name_ru", ""),
            "Risk": cfg["risk"],
            "Action": cfg["action"],
            "Enabled": cfg.get("enabled", True),
            "Triggered": int(mask.sum()),
            "Amount_KZT": float(df.loc[mask & money_mask, "Amount"].sum()),
        })
    return pd.DataFrame(rows)


def department_summary(df: pd.DataFrame, policy: dict) -> pd.DataFrame:
    money = base_currency_rows(df, policy)
    g = df.groupby("Department").agg(Transactions=("Transaction_ID", "count"))
    m = money.groupby("Department").agg(Total_KZT=("Amount", "sum"))
    f = money[money["Status"] != STATUS_COMPLIANT].groupby("Department").agg(
        Flagged_KZT=("Amount", "sum"), Flagged_Count=("Amount", "count"))
    out = g.join(m).join(f).fillna(0).reset_index()
    out["Flagged_Ratio"] = out.apply(lambda r: _safe_div(r["Flagged_KZT"], r["Total_KZT"]), axis=1)
    return out.sort_values("Flagged_KZT", ascending=False).reset_index(drop=True)


def category_summary(df: pd.DataFrame, policy: dict) -> pd.DataFrame:
    money = base_currency_rows(df, policy)
    g = money.groupby("Category").agg(Transactions=("Amount", "count"), Total_KZT=("Amount", "sum"),
                                      Average_KZT=("Amount", "mean"))
    f = money[money["Status"] != STATUS_COMPLIANT].groupby("Category").agg(Flagged_KZT=("Amount", "sum"))
    out = g.join(f).fillna(0).reset_index()
    out["Average_KZT"] = out["Average_KZT"].round(0)
    limits = {k.lower(): v["limit"] for k, v in policy["categories"].items()}
    out["Policy_Limit"] = out["Category"].str.lower().map(limits)
    return out.sort_values("Total_KZT", ascending=False).reset_index(drop=True)


def monthly_trend(df: pd.DataFrame, policy: dict) -> pd.DataFrame:
    money = base_currency_rows(df, policy)
    money = money[money["Date"].notna()].copy()
    if money.empty:
        return pd.DataFrame(columns=["Month", "Total_KZT", "Flagged_KZT"])
    money["Month"] = money["Date"].dt.to_period("M").astype(str)
    total = money.groupby("Month")["Amount"].sum()
    flagged = money[money["Status"] != STATUS_COMPLIANT].groupby("Month")["Amount"].sum()
    out = pd.DataFrame({"Total_KZT": total, "Flagged_KZT": flagged}).fillna(0).reset_index()
    return out


def employee_risk(df: pd.DataFrame, policy: dict, top: int = 10) -> pd.DataFrame:
    """Сотрудники с наибольшей суммой выявленных расходов.
    ТОЛЬКО для внутреннего просмотра финансовым отделом — в AI не передаётся."""
    money = base_currency_rows(df, policy)
    flagged = money[(money["Status"] != STATUS_COMPLIANT) & (money["Employee_ID"] != "")]
    if flagged.empty:
        return pd.DataFrame(columns=["Employee_ID", "Department", "Flagged_Count", "Flagged_KZT"])
    out = flagged.groupby(["Employee_ID", "Department"]).agg(
        Flagged_Count=("Amount", "count"), Flagged_KZT=("Amount", "sum")).reset_index()
    return out.sort_values("Flagged_KZT", ascending=False).head(top).reset_index(drop=True)


# ----------------------------------------------------------------------------
# Экспорт в Excel
# ----------------------------------------------------------------------------
STATUS_FILLS = {
    STATUS_COMPLIANT: "DCFCE7",
    STATUS_REVIEW: "FEF3C7",
    STATUS_VIOLATION: "FEE2E2",
}
HEADER_FILL = PatternFill("solid", fgColor="0B1F3A")
HEADER_FONT = Font(color="FFFFFF", bold=True)


def _style_sheet(ws, status_col: str | None = None):
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    headers = [c.value for c in ws[1]]
    for i, header in enumerate(headers, start=1):
        values = [str(ws.cell(row=r, column=i).value or "") for r in range(1, min(ws.max_row, 300) + 1)]
        width = min(max(len(v) for v in values) + 2, 60)
        ws.column_dimensions[get_column_letter(i)].width = max(width, 10)
        if header and any(k in str(header) for k in ("KZT", "Amount", "Limit", "Excess_Amount")):
            for r in range(2, ws.max_row + 1):
                ws.cell(row=r, column=i).number_format = "#,##0"
        if header and any(k in str(header) for k in ("Pct", "Ratio", "Rate")):
            for r in range(2, ws.max_row + 1):
                ws.cell(row=r, column=i).number_format = "0.0%"
    if status_col and status_col in headers:
        col = headers.index(status_col) + 1
        for r in range(2, ws.max_row + 1):
            cell = ws.cell(row=r, column=col)
            color = STATUS_FILLS.get(cell.value)
            if color:
                cell.fill = PatternFill("solid", fgColor=color)
    ws.auto_filter.ref = ws.dimensions


def export_to_excel(df: pd.DataFrame, policy: dict, kpis: dict | None = None) -> bytes:
    """Формирует финансовый отчёт Excel из нескольких листов."""
    kpis = kpis or compute_kpis(df, policy)
    export = df.copy()
    export["Date"] = export["Date"].dt.strftime("%Y-%m-%d")

    kpi_rows = [
        ("Total transactions", kpis["total_transactions"]),
        ("Compliant transactions", kpis["compliant_transactions"]),
        ("Requires review", kpis["review_transactions"]),
        ("Violations", kpis["violation_transactions"]),
        ("Compliance Rate", kpis["compliance_rate"]),
        ("Violation Rate", kpis["violation_rate"]),
        ("Total expenses, KZT", kpis["total_expenses"]),
        ("Flagged expenses, KZT", kpis["flagged_expenses"]),
        ("Flagged Expense Ratio", kpis["flagged_expense_ratio"]),
        ("Total overspending, KZT", kpis["total_overspending"]),
        ("Potential duplicate exposure, KZT", kpis["potential_duplicate_exposure"]),
        ("Expenses pending approval, KZT", kpis["expenses_pending_approval"]),
        ("Prohibited expenses, KZT", kpis["prohibited_expenses"]),
        ("Non-KZT transactions (manual review)", kpis["non_base_currency_transactions"]),
        ("Period", f"{kpis['period_start']} — {kpis['period_end']}"),
        ("Policy version", policy.get("version", "")),
        ("Note", "Identified financial risk is not equal to confirmed losses."),
    ]
    summary = pd.DataFrame(kpi_rows, columns=["Metric", "Value"])

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="Summary", index=False)
        export.to_excel(writer, sheet_name="Compliance_Check", index=False)
        export[export["Status"] != STATUS_COMPLIANT].to_excel(writer, sheet_name="Flagged", index=False)
        rule_summary(df, policy).to_excel(writer, sheet_name="Rule_Summary", index=False)
        department_summary(df, policy).to_excel(writer, sheet_name="By_Department", index=False)
        category_summary(df, policy).to_excel(writer, sheet_name="By_Category", index=False)

        ws = writer.sheets["Summary"]
        _style_sheet(ws)
        for r in range(2, ws.max_row + 1):
            label = ws.cell(row=r, column=1).value or ""
            cell = ws.cell(row=r, column=2)
            if "Rate" in label or "Ratio" in label:
                cell.number_format = "0.0%"
            elif "KZT" in label:
                cell.number_format = "#,##0"
        for name in ["Compliance_Check", "Flagged"]:
            _style_sheet(writer.sheets[name], status_col="Status")
        for name in ["Rule_Summary", "By_Department", "By_Category"]:
            _style_sheet(writer.sheets[name])
    return buffer.getvalue()
