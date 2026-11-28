"""
ai_report.py — подключение AI через API для аналитического заключения.

AI ВНУТРИ программы:
  ✔ интерпретирует уже рассчитанные KPI;
  ✔ пишет черновик аналитического заключения;
  ✔ предлагает меры финансового контроля.
  ✘ НЕ выполняет финансовые расчёты;
  ✘ НЕ принимает финальных решений;
  ✘ НЕ получает персональные данные (их отсекает governance.py).

Поддерживаемые провайдеры (настраиваются в файле .env):
  AI_PROVIDER=anthropic  -> Claude (ключ ANTHROPIC_API_KEY)
  AI_PROVIDER=openai     -> OpenAI (ключ OPENAI_API_KEY)
  AI_PROVIDER=offline    -> без API: шаблонный отчёт (для демонстрации без ключа)

Если ключа нет или API недоступен, программа не «падает», а формирует
офлайн-шаблон с явной пометкой, что он создан без AI.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4o-mini",
}

SYSTEM_PROMPT = """You are a financial control analyst assistant inside "SpendGuard", a corporate expense
compliance system. You receive an AGGREGATED, ANONYMISED summary that was produced by a deterministic
Python compliance engine.

Strict rules (AI Governance Policy):
1. Use ONLY the figures provided in the JSON. Do not recalculate, estimate or invent any numbers.
   If a figure is not provided, say that it is not available.
2. Do not attempt to identify, guess or mention individual employees. Never accuse anyone of fraud;
   use neutral wording such as "potential", "requires verification".
3. Identified risk is NOT equal to confirmed loss — state this explicitly.
4. You produce a DRAFT for human review. You do not approve, reject or make final decisions.
5. Keep it concise and professional (350–550 words). Use Markdown headings and bullet points.

Structure:
## Executive Summary
## Key Risk Areas
## Department Observations
## Recommended Control Measures
## Limitations of This Analysis
"""


@dataclass
class AIReportResult:
    text: str
    provider: str
    model: str
    mode: str            # "live" — ответ AI, "offline" — шаблон без AI
    error: str | None = None


def provider_status() -> dict:
    """Какой провайдер настроен и есть ли ключ (сам ключ не возвращается)."""
    provider = os.getenv("AI_PROVIDER", "anthropic").strip().lower()
    key_var = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(provider)
    has_key = bool(key_var and os.getenv(key_var, "").strip())
    model = os.getenv("AI_MODEL", "").strip() or DEFAULT_MODELS.get(provider, "—")
    return {"provider": provider, "model": model, "has_key": has_key,
            "live": provider in DEFAULT_MODELS and has_key}


def build_user_prompt(payload: dict, language: str = "English") -> str:
    return (
        f"Write the analytical conclusion in {language}.\n"
        "Here is the anonymised compliance summary (JSON):\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )


def _call_anthropic(prompt: str, model: str) -> str:
    import anthropic  # импорт внутри функции: библиотека нужна только при live-режиме

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    response = client.messages.create(
        model=model,
        max_tokens=1500,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(block.text for block in response.content if getattr(block, "type", "") == "text")


def _call_openai(prompt: str, model: str) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    response = client.chat.completions.create(
        model=model,
        max_completion_tokens=1500,
        messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
    )
    return response.choices[0].message.content or ""


def generate_report(payload: dict, language: str = "English") -> AIReportResult:
    """Генерирует аналитическое заключение. Вызывать ТОЛЬКО после одобрения governance.authorize_ai_request."""
    status = provider_status()
    if not status["live"]:
        reason = ("AI_PROVIDER is set to offline" if status["provider"] == "offline"
                  else f"API key for '{status['provider']}' is not configured in .env")
        return AIReportResult(offline_report(payload, language), "offline", "template", "offline", reason)

    prompt = build_user_prompt(payload, language)
    try:
        if status["provider"] == "anthropic":
            text = _call_anthropic(prompt, status["model"])
        else:
            text = _call_openai(prompt, status["model"])
        if not text.strip():
            raise RuntimeError("Empty response from AI provider")
        return AIReportResult(text.strip(), status["provider"], status["model"], "live")
    except Exception as exc:  # noqa: BLE001 — при сбое API работаем дальше в офлайн-режиме
        return AIReportResult(offline_report(payload, language), "offline", "template", "offline",
                              f"AI API call failed: {type(exc).__name__}: {exc}")


# ----------------------------------------------------------------------------
# Офлайн-шаблон (без AI) — чтобы приложение работало и без API-ключа
# ----------------------------------------------------------------------------
RECOMMENDATIONS = {
    "R01": ("Remind employees of category limits and add a pre-submission limit check.",
            "Напомнить сотрудникам о лимитах категорий и добавить проверку лимита до подачи отчёта."),
    "R02": ("Require written justification and manager sign-off for overspending above 20%.",
            "Требовать письменное обоснование и подпись руководителя при превышении лимита более чем на 20%."),
    "R03": ("Request missing receipts within 5 working days; do not reimburse until provided.",
            "Запросить недостающие чеки в течение 5 рабочих дней; не возмещать до их предоставления."),
    "R04": ("Reject prohibited expenses and repeat policy training for affected departments.",
            "Отклонить расходы запрещённых категорий и провести повторное обучение по политике."),
    "R05": ("Block payment of potential duplicates and verify receipts against original documents.",
            "Заблокировать выплату потенциальных дубликатов и сверить чеки с оригиналами."),
    "R06": ("Correct zero/negative entries through the formal adjustment procedure.",
            "Исправить нулевые и отрицательные суммы через официальную процедуру корректировки."),
    "R07": ("Monitor daily meal spending and consider per-diem allowances.",
            "Контролировать дневные расходы на питание; рассмотреть фиксированные суточные."),
    "R08": ("Review taxi usage patterns; consider corporate transport or a taxi account with caps.",
            "Проанализировать использование такси; рассмотреть корпоративный транспорт или аккаунт с лимитом."),
    "R09": ("Enforce mandatory manager approval in the workflow for large expenses.",
            "Сделать согласование руководителя обязательным шагом для крупных расходов."),
    "R10": ("Make the business purpose a mandatory field in the expense form.",
            "Сделать поле «бизнес-цель» обязательным в форме авансового отчёта."),
    "R11": ("Map unknown categories to the policy or extend the policy if the need is legitimate.",
            "Сопоставить неизвестные категории с политикой или дополнить политику."),
    "R12": ("Improve data entry controls (mandatory fields, date and number formats).",
            "Усилить контроль ввода данных (обязательные поля, формат дат и сумм)."),
    "R13": ("Convert foreign-currency expenses at the official rate during manual review.",
            "Пересчитать валютные расходы по официальному курсу при ручной проверке."),
}


def _money(v) -> str:
    return f"{v:,.0f}".replace(",", " ") + " KZT"


def offline_report(payload: dict, language: str = "English") -> str:
    k = payload["kpis"]
    ctx = payload["report_context"]
    rules = sorted(payload.get("rule_triggers", []), key=lambda r: (-r["count"], -r["amount_kzt"]))
    depts = sorted(payload.get("departments", []), key=lambda d: -d["flagged_kzt"])
    ru = language.lower().startswith("рус") or language.lower().startswith("rus")

    top_rules = rules[:4]
    top_dept = depts[0] if depts else None

    if ru:
        lines = [
            "> ⚠️ **Офлайн-шаблон**: отчёт сформирован без AI, по шаблону на основе рассчитанных KPI.",
            "",
            "## Резюме",
            f"За период {ctx['period'].replace(' to ', ' — ')} проверено **{k['total_transactions']}** операций на сумму "
            f"**{_money(k['total_expenses_kzt'])}**. Уровень соответствия политике — "
            f"**{k['compliance_rate_pct']}%**. Выявлено расходов с признаками риска: "
            f"**{_money(k['flagged_expenses_kzt'])}** ({k['flagged_expense_ratio_pct']}% от общей суммы).",
            "",
            "## Ключевые зоны риска",
        ]
        lines += [f"- **{r['rule']} — {r['name']}** ({r['risk']}): {r['count']} операц., {_money(r['amount_kzt'])}"
                  for r in top_rules] or ["- Нарушений не выявлено."]
        lines += ["", "## Наблюдения по департаментам"]
        if top_dept:
            lines.append(f"- Наибольшая сумма выявленных расходов — **{top_dept['department']}**: "
                         f"{_money(top_dept['flagged_kzt'])} ({top_dept['flagged_ratio_pct']}% расходов департамента).")
        lines += [f"- {d['department']}: {_money(d['flagged_kzt'])}" for d in depts[1:4] if d["flagged_kzt"] > 0]
        lines += ["", "## Рекомендуемые меры контроля"]
        lines += [f"- {RECOMMENDATIONS[r['rule']][1]}" for r in top_rules if r["rule"] in RECOMMENDATIONS]
        lines += ["", "## Ограничения анализа",
                  "- Выявленный риск не равен фактическим потерям: часть операций может быть подтверждена документами.",
                  f"- Операции в иностранной валюте ({k['non_kzt_transactions_for_manual_review']}) требуют ручного пересчёта.",
                  "- Документ является черновиком и требует проверки и утверждения ответственным сотрудником."]
    else:
        lines = [
            "> ⚠️ **Offline template**: generated without AI from the calculated KPIs.",
            "",
            "## Executive Summary",
            f"For the period {ctx['period']}, **{k['total_transactions']}** transactions totalling "
            f"**{_money(k['total_expenses_kzt'])}** were reviewed. The policy compliance rate is "
            f"**{k['compliance_rate_pct']}%**. Expenses with risk indicators amount to "
            f"**{_money(k['flagged_expenses_kzt'])}** ({k['flagged_expense_ratio_pct']}% of total spend).",
            "",
            "## Key Risk Areas",
        ]
        lines += [f"- **{r['rule']} — {r['name']}** ({r['risk']}): {r['count']} transaction(s), {_money(r['amount_kzt'])}"
                  for r in top_rules] or ["- No policy breaches identified."]
        lines += ["", "## Department Observations"]
        if top_dept:
            lines.append(f"- The highest flagged amount is in **{top_dept['department']}**: "
                         f"{_money(top_dept['flagged_kzt'])} ({top_dept['flagged_ratio_pct']}% of the department's spend).")
        lines += [f"- {d['department']}: {_money(d['flagged_kzt'])}" for d in depts[1:4] if d["flagged_kzt"] > 0]
        lines += ["", "## Recommended Control Measures"]
        lines += [f"- {RECOMMENDATIONS[r['rule']][0]}" for r in top_rules if r["rule"] in RECOMMENDATIONS]
        lines += ["", "## Limitations of This Analysis",
                  "- Identified risk is not equal to confirmed loss: some items may be justified once documents are provided.",
                  f"- Foreign-currency transactions ({k['non_kzt_transactions_for_manual_review']}) require manual conversion.",
                  "- This is a draft and must be reviewed and approved by an authorised employee."]
    return "\n".join(lines)
