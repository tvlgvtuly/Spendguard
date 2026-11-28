# SpendGuard — Architecture

## Data flow

```
 Excel / CSV (150 expenses)
          │
          ▼
 validation.py ── column mapping, type conversion, row-level data issues
          │
          ▼
 compliance.py ── 13 deterministic rules (R01–R13) from policy.json      ◄── NO AI
          │       → limit, excess, excess %, triggered rules, risk, status
          ▼
 analytics.py ── KPIs, summaries, charts data, Excel export               ◄── NO AI
          │
          ├──────────────► Dashboard / Transactions / Excel report
          ▼
 governance.py ── anonymised aggregated payload + Gateway checks G1–G6
          │
     ┌────┴─────┐
 Authorized   Unauthorized ──► AI Request Blocked (logged)
     │
     ▼
 ai_report.py ── AI API (Claude / OpenAI) or offline template → DRAFT
     │
     ▼
 governance.verify_report_figures ── numbers checked against the source
     │
     ▼
 Human Review (Finance Manager / Internal Control) ── approve / edit / reject
     │
     ▼
 Approved report (.md)

 audit_log.py records every step → logs/audit_log.jsonl
```

## Files

| File | Responsibility |
|---|---|
| `app.py` | Streamlit web interface (6 tabs) |
| `validation.py` | Reading Excel/CSV and data quality checks |
| `compliance.py` | Rule engine R01–R13, risk level and status |
| `analytics.py` | KPIs, summaries, Excel export |
| `governance.py` | AI gateway, anonymisation, PII scanner, figure verification |
| `ai_report.py` | AI API connection and offline template |
| `audit_log.py` | Audit trail |
| `policy.json` | Expense limits, rules, governance settings |
| `data/generate_sample_data.py` | Creates the fictional demo dataset |
| `tests/` | 52 automated tests (pytest) |

## Rules

| Rule | Description | Risk | Action |
|---|---|---|---|
| R01 | Category limit exceeded (≤ 20%) | Medium | Review |
| R02 | Limit exceeded by more than 20% | High | Review |
| R03 | Required receipt missing | High | Review |
| R04 | Prohibited category (Alcohol, Personal Expenses) | Critical | Violation |
| R05 | Potential duplicate (same receipt, or same day + category + amount) | High | Violation |
| R06 | Zero or negative amount | High | Violation |
| R07 | Daily meals limit (25 000 ₸) exceeded | Medium | Review |
| R08 | Monthly taxi limit per employee (100 000 ₸) exceeded | High | Violation |
| R09 | Expense ≥ 100 000 ₸ without manager approval | High | Review |
| R10 | Business purpose not specified | Medium | Review |
| R11 | Unknown category | Review | Review |
| R12 | Invalid or incomplete data | High | Review |
| R13 | Non-KZT currency — manual conversion | Review | Review |

**Risk level** of a transaction = the highest risk among triggered rules (Low < Review < Medium < High < Critical).
**Status** = *Violation* if any triggered rule has action “Violation”, otherwise *Requires Review* if any rule triggered, otherwise *Compliant*.

## KPI formulas

| KPI | Formula |
|---|---|
| Compliance Rate | Compliant transactions / Total transactions |
| Violation Rate | Violations / Total transactions |
| Flagged Expense Ratio | Flagged expenses / Total expenses |
| Total Overspending | Σ (Actual − Limit) for R01/R02 |
| Potential Duplicate Exposure | Σ amounts of repeated (duplicate) submissions |
| Expenses Pending Approval | Σ amounts with status *Requires Review* |
| Prohibited Spend | Σ amounts in prohibited categories |

Monetary KPIs include only positive KZT amounts; foreign-currency items go to manual review (R13).
**Identified risk is not equal to actual loss.**
