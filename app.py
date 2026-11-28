"""
app.py — главная страница сайта SpendGuard (интерфейс на Streamlit).

Запуск:  streamlit run app.py

Этот файл отвечает только за интерфейс. Вся логика находится в отдельных модулях:
  validation.py  -> проверка исходных данных
  compliance.py  -> правила R01–R13
  analytics.py   -> KPI, графики, экспорт Excel
  governance.py  -> ограничения AI
  ai_report.py   -> подключение AI через API
  audit_log.py   -> журнал действий
"""

from __future__ import annotations

import copy
import io
import json
import uuid
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ai_report import generate_report, provider_status
from analytics import (category_summary, compute_kpis, department_summary, employee_risk, export_to_excel,
                       monthly_trend, risk_distribution, rule_summary)
from audit_log import file_fingerprint, log_event, read_log
from compliance import (RISK_ORDER, STATUS_COMPLIANT, STATUS_REVIEW, STATUS_VIOLATION, check_single_expense,
                        fmt_kzt, run_compliance)
from governance import authorize_ai_request, build_ai_payload, can_approve, verify_report_figures
from validation import load_and_validate, load_policy

BASE_DIR = Path(__file__).resolve().parent
SAMPLE_FILE = BASE_DIR / "data" / "sample_expenses.xlsx"

# Цвета: статусы и уровни риска (зелёный / жёлтый / оранжевый / красный + синий для ручной проверки)
NAVY = "#0B1F3A"
STATUS_COLORS = {STATUS_COMPLIANT: "#0aac23", STATUS_REVIEW: "#fbb315", STATUS_VIOLATION: "#dc3c3d"}
RISK_COLORS = {"Compliant": "#0aac23", "Low": "#0aac23", "Review": "#257de0", "Medium": "#fbb315",
               "High": "#f18a59", "Critical": "#dc3c3d"}
SERIES_BLUE, SERIES_ORANGE = "#257de0", "#f47230"

st.set_page_config(page_title="SpendGuard — Expense Compliance", page_icon="🛡️", layout="wide",
                   initial_sidebar_state="expanded")

# ----------------------------------------------------------------------------
# Стили
# ----------------------------------------------------------------------------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, .stApp, .stMarkdown, button, input, textarea, select { font-family: 'Inter', system-ui, sans-serif; }
.stApp { background: #F4F6FA; }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1420px; }
footer { visibility: hidden; }

.sg-hero { background: linear-gradient(120deg, #0B1F3A 0%, #12355B 55%, #0F766E 100%);
  border-radius: 22px; padding: 28px 34px; color: #fff; display: flex; align-items: center;
  justify-content: space-between; gap: 24px; box-shadow: 0 14px 34px rgba(11,31,58,.20); margin-bottom: 1.3rem; }
.sg-hero-left { display: flex; align-items: center; gap: 20px; }
.sg-hero h1 { color: #fff !important; font-size: 2.2rem; font-weight: 800; margin: 0; padding: 0; letter-spacing: -.02em; }
.sg-hero .sub { color: #CFE3F5; margin: 2px 0 0; font-size: 1.02rem; font-weight: 500; }
.sg-badge { display: inline-block; padding: 4px 11px; border-radius: 999px; background: rgba(255,255,255,.10);
  border: 1px solid rgba(255,255,255,.22); font-size: .76rem; margin: 12px 6px 0 0; color: #E6F4F1; font-weight: 500; }
.sg-hero-right { text-align: right; color: #CFE3F5; font-size: .82rem; line-height: 1.6; }
.sg-hero-right b { color: #fff; }

.sg-card { background: #fff; border-radius: 16px; padding: 18px 20px; border: 1px solid #E4E9F2;
  box-shadow: 0 1px 2px rgba(16,24,40,.04); height: 100%; }
.sg-kpi { border-top: 4px solid var(--accent, #0F766E); }
.sg-kpi-label { color: #5B6B82; font-size: .74rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; }
.sg-kpi-value { color: #0B1F3A; font-size: 1.85rem; font-weight: 800; margin-top: 6px; letter-spacing: -.02em; white-space: nowrap; }
.sg-kpi-sub { color: #7A8AA0; font-size: .8rem; margin-top: 3px; }
.sg-kpi.small .sg-kpi-value { font-size: 1.35rem; }

.sg-section { font-size: 1.08rem; font-weight: 700; color: #0B1F3A; margin: 2px 0 2px; }
.sg-caption { color: #6B7A90; font-size: .85rem; margin-bottom: 8px; }

.sg-pill { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: .78rem; font-weight: 700; }

.sg-check { display: flex; gap: 12px; align-items: flex-start; padding: 11px 14px; border-radius: 12px;
  background: #F0FDF4; border: 1px solid #BBF7D0; margin-bottom: 8px; }
.sg-check.fail { background: #FEF2F2; border-color: #FECACA; }
.sg-check .ic { font-size: 1.05rem; line-height: 1.3; }
.sg-check .t { font-weight: 700; color: #0B1F3A; font-size: .9rem; }
.sg-check .m { color: #5B6B82; font-size: .8rem; }

.sg-flow { display: flex; align-items: stretch; gap: 8px; flex-wrap: wrap; margin: 4px 0 6px; }
.sg-node { flex: 1 1 120px; background: #fff; border: 1.5px solid #D6DEEA; border-radius: 14px; padding: 12px 12px;
  text-align: center; min-width: 120px; }
.sg-node .h { font-weight: 700; color: #0B1F3A; font-size: .86rem; }
.sg-node .d { color: #6B7A90; font-size: .74rem; margin-top: 2px; }
.sg-node.on { border-color: #0F766E; background: #ECFDF5; }
.sg-node.block { border-color: #dc3c3d; background: #FEF2F2; }
.sg-node.wait { border-style: dashed; }
.sg-arrow { align-self: center; color: #9AA8BC; font-weight: 700; }

.sg-draft { background: #FFFBEB; border: 1px solid #FDE68A; color: #92400E; border-radius: 12px;
  padding: 10px 14px; font-weight: 600; font-size: .88rem; margin-bottom: 10px; }
.sg-approved { background: #ECFDF5; border: 1px solid #A7F3D0; color: #065F46; border-radius: 12px;
  padding: 12px 16px; font-weight: 600; }
[class*="st-key-card_report"] h2 { font-size: 1.2rem; margin-top: .6rem; color: #0B1F3A; }
[class*="st-key-card_report"] h3 { font-size: 1.05rem; }
.sg-report { background: #fff; border: 1px solid #E4E9F2; border-radius: 16px; padding: 8px 26px 14px; }

.sg-rule { border-left: 4px solid var(--c); background: #fff; border-radius: 10px; padding: 10px 14px; margin-bottom: 8px;
  border-top: 1px solid #EEF2F7; border-right: 1px solid #EEF2F7; border-bottom: 1px solid #EEF2F7; }
.sg-rule .rid { font-weight: 800; color: #0B1F3A; }
.sg-rule .rm { color: #44546A; font-size: .88rem; }

.sg-bar { height: 12px; border-radius: 999px; background: #E8EDF4; overflow: hidden; position: relative; }
.sg-bar > div { height: 100%; border-radius: 999px; }

[class*="st-key-card"] { background: #fff; border: 1px solid #E4E9F2; border-radius: 16px; padding: 16px 18px 8px;
  box-shadow: 0 1px 2px rgba(16,24,40,.04); }

.stTabs [data-baseweb="tab-list"], .stTabs [role="tablist"] { gap: 4px; background: #fff; padding: 6px;
  border-radius: 14px; border: 1px solid #E4E9F2; }
.stTabs [data-baseweb="tab"], .stTabs [role="tab"] { min-height: 40px; border-radius: 10px; padding: 8px 16px;
  font-weight: 600; display: flex; align-items: center; }
.stTabs [role="tab"] p { font-weight: 600; }
.stTabs [aria-selected="true"] { background: #0B1F3A; }
.stTabs [aria-selected="true"] p { color: #fff !important; }
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"],
.stTabs .react-aria-SelectionIndicator { display: none; }
section[data-testid="stSidebar"] { background: #fff; border-right: 1px solid #E4E9F2; }
.sg-side-logo { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.sg-side-logo b { font-size: 1.25rem; color: #0B1F3A; }
.sg-side-box { background: #F4F6FA; border-radius: 12px; padding: 10px 12px; font-size: .82rem; color: #44546A; margin: 6px 0; }
.sg-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; }

div.stButton > button[kind="primary"], div.stDownloadButton > button[kind="primary"] {
  background: #0F766E; border: 0; font-weight: 700; border-radius: 12px; }
div.stButton > button { border-radius: 12px; font-weight: 600; }
</style>
""", unsafe_allow_html=True)

SHIELD_SVG = """<svg width="{s}" height="{s}" viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
<path d="M24 3 6 10v12c0 11.5 7.7 20.6 18 23 10.3-2.4 18-11.5 18-23V10L24 3Z" fill="{bg}"/>
<path d="m16 24.5 5.5 5.5L33 18.5" stroke="{fg}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""


# ----------------------------------------------------------------------------
# Вспомогательные функции интерфейса
# ----------------------------------------------------------------------------
def pct(v: float, nd: int = 1) -> str:
    return f"{v * 100:.{nd}f}%"


def kpi_card(label: str, value: str, sub: str = "", accent: str = "#0F766E", small: bool = False) -> str:
    cls = "sg-card sg-kpi small" if small else "sg-card sg-kpi"
    return (f'<div class="{cls}" style="--accent:{accent}"><div class="sg-kpi-label">{label}</div>'
            f'<div class="sg-kpi-value">{value}</div><div class="sg-kpi-sub">{sub}</div></div>')


def pill(text: str, color: str) -> str:
    return f'<span class="sg-pill" style="background:{color}22;color:{color};border:1px solid {color}55">{text}</span>'


def section(title: str, caption: str = ""):
    st.markdown(f'<div class="sg-section">{title}</div>' + (f'<div class="sg-caption">{caption}</div>' if caption else ""),
                unsafe_allow_html=True)


def style_fig(fig: go.Figure, height: int = 320) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=8, b=8), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, system-ui, sans-serif", color="#44546A", size=12),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=None),
        hoverlabel=dict(bgcolor="#fff", bordercolor="#D6DEEA", font=dict(color=NAVY)),
    )
    fig.update_xaxes(gridcolor="#EEF2F7", zeroline=False, linecolor="#D6DEEA")
    fig.update_yaxes(gridcolor="#EEF2F7", zeroline=False, linecolor="#D6DEEA")
    return fig


def checks_html(checks) -> str:
    out = []
    for c in checks:
        cls = "sg-check" if c.passed else "sg-check fail"
        icon = "✅" if c.passed else "⛔"
        out.append(f'<div class="{cls}"><div class="ic">{icon}</div><div><div class="t">{c.code} · {c.name}</div>'
                   f'<div class="m">{c.message}</div></div></div>')
    return "".join(out)


# ----------------------------------------------------------------------------
# Состояние сессии
# ----------------------------------------------------------------------------
ss = st.session_state
ss.setdefault("session_id", uuid.uuid4().hex[:8])
if "policy" not in ss:
    ss.policy = load_policy()
for _key in ["file_bytes", "file_name", "upload_id", "validation", "results", "kpis", "ai_result",
             "ai_payload", "ai_verification", "gateway", "review", "last_blocked"]:
    ss.setdefault(_key, None)

policy = ss.policy
gov = policy["governance"]


def reset_ai_state():
    ss.ai_result = ss.ai_payload = ss.ai_verification = ss.gateway = ss.review = ss.last_blocked = None


def run_analysis(role: str, log_upload: bool = True):
    """Валидация -> проверка правилами -> KPI. Всё без AI."""
    result = load_and_validate(io.BytesIO(ss.file_bytes), ss.file_name)
    ss.validation = result
    if log_upload:
        log_event("FILE_UPLOADED", role, ss.session_id,
                  {"file": ss.file_name, "sha256_16": file_fingerprint(ss.file_bytes), "bytes": len(ss.file_bytes)})
    if not result.is_valid:
        log_event("DATA_VALIDATION", role, ss.session_id, {"errors": result.errors}, outcome="FAILED")
        ss.results = ss.kpis = None
        reset_ai_state()
        return
    log_event("DATA_VALIDATION", role, ss.session_id,
              {"rows": result.rows_total, "rows_with_issues": result.rows_with_issues})
    df = run_compliance(result.df, policy)
    ss.results = df
    ss.kpis = compute_kpis(df, policy)
    reset_ai_state()
    k = ss.kpis
    log_event("COMPLIANCE_ANALYSIS", role, ss.session_id, {
        "transactions": k["total_transactions"], "compliant": k["compliant_transactions"],
        "review": k["review_transactions"], "violations": k["violation_transactions"],
        "compliance_rate": round(k["compliance_rate"], 4), "policy_version": policy.get("version"),
        "ai_used": False})


# ----------------------------------------------------------------------------
# Боковая панель
# ----------------------------------------------------------------------------
with st.sidebar:
    st.markdown(f'<div class="sg-side-logo">{SHIELD_SVG.format(s=34, bg=NAVY, fg="#2DD4BF")}<b>SpendGuard</b></div>',
                unsafe_allow_html=True)
    st.caption("Automated Corporate Expense Compliance System with AI Governance")

    role = st.selectbox("👤 Your role", gov["roles"], index=1,
                        help="Role-based access: only Finance Manager and Internal Control may request "
                             "AI reports and approve them. Only Internal Control may edit the policy.")
    rights = []
    rights.append(("Run compliance analysis", True))
    rights.append(("Request AI report", role in gov["authorized_ai_roles"]))
    rights.append(("Approve AI report", can_approve(role, policy)))
    rights.append(("Edit expense policy", role in gov.get("policy_editor_roles", [])))
    st.markdown('<div class="sg-side-box">' + "<br>".join(
        f'{"✅" if ok else "🚫"} {name}' for name, ok in rights) + "</div>", unsafe_allow_html=True)

    st.markdown("**AI connection**")
    ps = provider_status()
    if ps["live"]:
        st.markdown(f'<div class="sg-side-box"><span class="sg-dot" style="background:#0aac23"></span>'
                    f'<b>Live</b> · {ps["provider"].title()}<br><span style="font-size:.75rem">Model: {ps["model"]}</span></div>',
                    unsafe_allow_html=True)
    else:
        st.markdown('<div class="sg-side-box"><span class="sg-dot" style="background:#fbb315"></span>'
                    '<b>Offline template</b><br><span style="font-size:.75rem">Add an API key to <code>.env</code> '
                    'to enable live AI. The app works fully without it.</span></div>', unsafe_allow_html=True)

    st.markdown("**Expense policy**")
    enabled_rules = sum(1 for r in policy["rules"].values() if r.get("enabled", True))
    st.markdown(f'<div class="sg-side-box">Version <b>{policy["version"]}</b> · effective {policy["effective_date"]}<br>'
                f'{len(policy["categories"])} categories · {enabled_rules}/{len(policy["rules"])} rules active<br>'
                f'Base currency: {policy["base_currency"]}</div>', unsafe_allow_html=True)

    st.markdown("---")
    if st.button("↺ Start new session", width="stretch"):
        for key in list(ss.keys()):
            del ss[key]
        st.rerun()
    st.caption(f"Session `{ss.session_id}` · fictional demo data")

# ----------------------------------------------------------------------------
# Шапка
# ----------------------------------------------------------------------------
st.markdown(f"""
<div class="sg-hero">
  <div class="sg-hero-left">
    {SHIELD_SVG.format(s=64, bg="rgba(255,255,255,.12)", fg="#5EEAD4")}
    <div>
      <h1>SpendGuard</h1>
      <div class="sub">Corporate Expense Intelligence &amp; Compliance</div>
      <span class="sg-badge">🔒 Personal data excluded</span>
      <span class="sg-badge">🧮 Calculations without AI</span>
      <span class="sg-badge">👤 Human-in-the-loop approval</span>
      <span class="sg-badge">📜 Full audit trail</span>
    </div>
  </div>
  <div class="sg-hero-right">Role: <b>{role}</b><br>Policy v{policy["version"]} · {policy["base_currency"]}<br>
  {datetime.now().strftime("%d %b %Y, %H:%M")}</div>
</div>
""", unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# Загрузка данных
# ----------------------------------------------------------------------------
with st.container(key="card_upload"):
    up_col, demo_col = st.columns([3, 2], gap="large")
    with up_col:
        section("1 · Upload corporate expenses", "Excel (.xlsx) or CSV (.csv). Required columns: Transaction_ID, "
                "Employee_ID, Date, Category, Amount. Recommended: Department, Currency, Receipt_Available, "
                "Receipt_ID, Business_Purpose, Manager_Approval.")
        uploaded = st.file_uploader("Upload file", type=["xlsx", "csv"], label_visibility="collapsed")
        if uploaded is not None:
            upload_id = f"{uploaded.name}-{uploaded.size}"
            if upload_id != ss.upload_id:
                ss.upload_id = upload_id
                ss.file_bytes = uploaded.getvalue()
                ss.file_name = uploaded.name
                ss.results = ss.kpis = ss.validation = None
                reset_ai_state()
    with demo_col:
        section("No file at hand?", "Use the fictional dataset: 150 expenses, Jan–Mar 2026, with planted violations.")
        b1, b2 = st.columns(2)
        with b1:
            if st.button("📂 Load demo data", width="stretch"):
                ss.file_bytes = SAMPLE_FILE.read_bytes()
                ss.file_name = SAMPLE_FILE.name
                ss.results = ss.kpis = ss.validation = None
                reset_ai_state()
        with b2:
            st.download_button("⬇ Excel template", data=SAMPLE_FILE.read_bytes(), file_name="spendguard_template.xlsx",
                               width="stretch")

    run_col, info_col = st.columns([1, 3], gap="large")
    with run_col:
        st.button("▶ Run Compliance Analysis", type="primary", width="stretch",
                  disabled=ss.file_bytes is None, on_click=run_analysis, args=(role,))
    with info_col:
        if ss.file_name:
            st.markdown(f"📄 **{ss.file_name}** · {len(ss.file_bytes) / 1024:.1f} KB · "
                        f"{'analysed ✅' if ss.results is not None else 'ready for analysis'}")
        else:
            st.markdown('<span style="color:#7A8AA0">Upload a file or load the demo dataset to begin.</span>',
                        unsafe_allow_html=True)

val = ss.validation
if val is not None and val.errors:
    st.error("**Data validation failed** — the analysis was not performed.\n\n" + "\n".join(f"- {e}" for e in val.errors))
elif val is not None and val.warnings:
    with st.expander(f"ℹ️ Data validation: {val.rows_total} rows checked · {len(val.warnings)} note(s)"):
        for w in val.warnings:
            st.markdown(f"- {w}")

df: pd.DataFrame | None = ss.results
kpis: dict | None = ss.kpis

# ----------------------------------------------------------------------------
# KPI
# ----------------------------------------------------------------------------
if df is not None:
    st.write("")
    c = st.columns(4, gap="medium")
    c[0].markdown(kpi_card("Total Expenses", fmt_kzt(kpis["total_expenses"]),
                           f'{kpis["period_start"]} → {kpis["period_end"]}', NAVY), unsafe_allow_html=True)
    c[1].markdown(kpi_card("Compliance Rate", pct(kpis["compliance_rate"], 0),
                           f'{kpis["compliant_transactions"]} of {kpis["total_transactions"]} transactions',
                           "#0aac23"), unsafe_allow_html=True)
    c[2].markdown(kpi_card("Flagged Expenses", fmt_kzt(kpis["flagged_expenses"]),
                           f'{pct(kpis["flagged_expense_ratio"])} of total spend', "#dc3c3d"), unsafe_allow_html=True)
    c[3].markdown(kpi_card("Transactions Reviewed", f'{kpis["total_transactions"]}',
                           f'{kpis["review_transactions"]} need review · {kpis["violation_transactions"]} violations',
                           "#257de0"), unsafe_allow_html=True)
    st.write("")
    c = st.columns(4, gap="medium")
    c[0].markdown(kpi_card("Total Overspending", fmt_kzt(kpis["total_overspending"]), "Sum of excess over limits",
                           "#f18a59", True), unsafe_allow_html=True)
    c[1].markdown(kpi_card("Duplicate Exposure", fmt_kzt(kpis["potential_duplicate_exposure"]),
                           "Potential double payments", "#f18a59", True), unsafe_allow_html=True)
    c[2].markdown(kpi_card("Pending Approval", fmt_kzt(kpis["expenses_pending_approval"]),
                           "Expenses requiring review", "#fbb315", True), unsafe_allow_html=True)
    c[3].markdown(kpi_card("Prohibited Spend", fmt_kzt(kpis["prohibited_expenses"]),
                           "Alcohol, personal expenses", "#dc3c3d", True), unsafe_allow_html=True)
    st.write("")

tabs = st.tabs(["📊 Dashboard", "🔎 Transactions", "🤖 AI Governance & Report", "📋 Policy & Rules",
                "🧮 Simulator", "📜 Audit Log"])


def need_data():
    st.info("Run the compliance analysis first: upload a file (or load the demo dataset) and press "
            "**Run Compliance Analysis**.")


# ============================================================================
# TAB 1 — DASHBOARD
# ============================================================================
with tabs[0]:
    if df is None:
        need_data()
        st.markdown("#### How SpendGuard works")
        steps = [("📥", "Upload", "Excel / CSV with corporate expenses"),
                 ("🧪", "Validate", "Completeness and format checks"),
                 ("⚖️", "Rule engine", "13 policy rules, pure Python, no AI"),
                 ("🛡️", "AI gateway", "Permissions + anonymisation"),
                 ("📈", "Report", "Dashboard, Excel export, AI draft"),
                 ("👤", "Human decision", "Manager approves the final report")]
        cols = st.columns(len(steps))
        for col, (icon, title, desc) in zip(cols, steps):
            col.markdown(f'<div class="sg-card" style="text-align:center"><div style="font-size:1.6rem">{icon}</div>'
                         f'<div style="font-weight:700;color:{NAVY};margin-top:4px">{title}</div>'
                         f'<div class="sg-kpi-sub">{desc}</div></div>', unsafe_allow_html=True)
    else:
        left, right = st.columns([1, 1.35], gap="medium")
        with left:
            with st.container(key="card_risk"):
                section("Risk Distribution", "Highest risk level detected per transaction")
                rd = risk_distribution(df)
                rd = rd[rd["Transactions"] > 0]
                fig = go.Figure(go.Pie(
                    labels=rd["Risk_Level"], values=rd["Transactions"], hole=0.62, sort=False,
                    marker=dict(colors=[RISK_COLORS[r] for r in rd["Risk_Level"]], line=dict(color="#fff", width=2)),
                    text=[f"{v:.0%}" if v >= 0.05 else "" for v in rd["Share"]], textinfo="text",
                    textfont=dict(color="#fff", size=12),
                    hovertemplate="<b>%{label}</b><br>%{value} transactions<br>%{percent}<extra></extra>"))
                fig.add_annotation(text=f"<b>{pct(kpis['compliance_rate'], 0)}</b><br><span style='font-size:12px'>compliant</span>",
                                   showarrow=False, font=dict(size=26, color=NAVY))
                fig = style_fig(fig, 330)
                fig.update_layout(legend=dict(orientation="v", y=0.5, x=1.0, yanchor="middle"))
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        with right:
            with st.container(key="card_dept"):
                section("Flagged Expenses by Department", "Amount of non-compliant expenses, KZT")
                ds = department_summary(df, policy).sort_values("Flagged_KZT")
                fig = go.Figure(go.Bar(
                    x=ds["Flagged_KZT"], y=ds["Department"], orientation="h", marker_color=SERIES_BLUE,
                    marker=dict(cornerradius=4), text=[fmt_kzt(v) for v in ds["Flagged_KZT"]], textposition="outside",
                    customdata=ds[["Flagged_Count", "Total_KZT", "Flagged_Ratio"]].values,
                    hovertemplate="<b>%{y}</b><br>Flagged: %{x:,.0f} ₸ (%{customdata[0]} transactions)"
                                  "<br>Department spend: %{customdata[1]:,.0f} ₸<br>Flagged share: %{customdata[2]:.1%}<extra></extra>"))
                fig = style_fig(fig, 330)
                fig.update_xaxes(showticklabels=False, showgrid=False, range=[0, ds["Flagged_KZT"].max() * 1.35 + 1])
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        st.write("")
        left, right = st.columns([1.35, 1], gap="medium")
        with left:
            with st.container(key="card_rules"):
                section("Policy Rules Triggered", "Number of transactions per rule · colour = risk level")
                rs = rule_summary(df, policy)
                rs = rs[rs["Triggered"] > 0].sort_values("Triggered")
                labels = [f"{r} · {d}" for r, d in zip(rs["Rule"], rs["Description"])]
                fig = go.Figure(go.Bar(
                    x=rs["Triggered"], y=labels, orientation="h",
                    marker=dict(color=[RISK_COLORS[r] for r in rs["Risk"]], cornerradius=4),
                    text=rs["Triggered"], textposition="outside",
                    customdata=rs[["Risk", "Action", "Amount_KZT"]].values,
                    hovertemplate="<b>%{y}</b><br>Risk: %{customdata[0]} · Action: %{customdata[1]}"
                                  "<br>Transactions: %{x}<br>Amount: %{customdata[2]:,.0f} ₸<extra></extra>"))
                fig = style_fig(fig, max(260, 34 * len(rs) + 40))
                fig.update_xaxes(showticklabels=False, showgrid=False, range=[0, rs["Triggered"].max() * 1.25 + 0.5])
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        with right:
            with st.container(key="card_trend"):
                section("Monthly Trend", "Total vs flagged expenses, KZT")
                mt = monthly_trend(df, policy)
                fig = go.Figure()
                fig.add_bar(x=mt["Month"], y=mt["Total_KZT"], name="Total expenses", marker_color=SERIES_BLUE,
                            marker=dict(cornerradius=4), hovertemplate="%{x}<br>Total: %{y:,.0f} ₸<extra></extra>")
                fig.add_bar(x=mt["Month"], y=mt["Flagged_KZT"], name="Flagged", marker_color=SERIES_ORANGE,
                            marker=dict(cornerradius=4), hovertemplate="%{x}<br>Flagged: %{y:,.0f} ₸<extra></extra>")
                fig = style_fig(fig, max(260, 34 * len(rs) + 40))
                fig.update_layout(barmode="group", bargap=0.35, bargroupgap=0.08)
                fig.update_yaxes(tickformat=",.0f")
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        st.write("")
        left, right = st.columns([1.35, 1], gap="medium")
        with left:
            with st.container(key="card_categories"):
                section("Spend by Category", "Policy limit applies per transaction")
                cs = category_summary(df, policy)
                st.dataframe(
                    cs, hide_index=True, width="stretch",
                    column_config={
                        "Total_KZT": st.column_config.NumberColumn("Total, ₸", format="localized"),
                        "Average_KZT": st.column_config.NumberColumn("Average, ₸", format="localized"),
                        "Flagged_KZT": st.column_config.NumberColumn("Flagged, ₸", format="localized"),
                        "Policy_Limit": st.column_config.NumberColumn("Limit, ₸", format="localized"),
                    })
        with right:
            with st.container(key="card_employees"):
                section("Employees with Highest Flagged Amounts", "🔒 Internal use only — never sent to AI")
                er = employee_risk(df, policy, top=6)
                st.dataframe(er, hide_index=True, width="stretch", column_config={
                    "Flagged_KZT": st.column_config.NumberColumn("Flagged, ₸", format="localized"),
                    "Flagged_Count": st.column_config.NumberColumn("Items")})
        st.info("**Identified financial risk ≠ actual losses.** A transaction without a receipt may turn out to be "
                "justified once documents are provided. Flagged amounts show exposure that needs verification.",
                icon="💡")

# ============================================================================
# TAB 2 — TRANSACTIONS
# ============================================================================
with tabs[1]:
    if df is None:
        need_data()
    else:
        f1, f2, f3, f4 = st.columns([1.2, 1.2, 1.2, 1.4])
        status_f = f1.multiselect("Status", [STATUS_COMPLIANT, STATUS_REVIEW, STATUS_VIOLATION],
                                  default=[STATUS_REVIEW, STATUS_VIOLATION])
        risk_f = f2.multiselect("Risk level", ["Low", "Review", "Medium", "High", "Critical"])
        dept_f = f3.multiselect("Department", sorted(df["Department"].unique()))
        search = f4.text_input("Search (ID, employee, category, rule)", placeholder="e.g. R02 or Hotel")

        view = df.copy()
        if status_f:
            view = view[view["Status"].isin(status_f)]
        if risk_f:
            view = view[view["Risk_Level"].isin(risk_f)]
        if dept_f:
            view = view[view["Department"].isin(dept_f)]
        if search:
            s = search.strip().lower()
            mask = view[["Transaction_ID", "Employee_ID", "Category", "Triggered_Rules", "Department"]] \
                .apply(lambda col: col.astype(str).str.lower().str.contains(s, regex=False)).any(axis=1)
            view = view[mask]

        cols = ["Transaction_ID", "Date", "Employee_ID", "Department", "Category", "Amount", "Currency",
                "Policy_Limit", "Excess_Amount", "Excess_Pct", "Triggered_Rules", "Risk_Level", "Status"]
        show = view[cols].copy()
        show["Date"] = show["Date"].dt.strftime("%Y-%m-%d")
        show["Excess_Pct"] = show["Excess_Pct"].apply(lambda v: "—" if pd.isna(v) else f"{v:.1%}")

        def color_status(v):
            c = STATUS_COLORS.get(v)
            return f"background-color:{c}26;color:{NAVY};font-weight:600" if c else ""

        def color_risk(v):
            c = RISK_COLORS.get(v)
            return f"color:{c};font-weight:700" if c and v != "Low" else ""

        styled = (show.style
                  .format({"Amount": "{:,.0f}", "Policy_Limit": "{:,.0f}", "Excess_Amount": "{:,.0f}",
                           }, na_rep="—")
                  .map(color_status, subset=["Status"]).map(color_risk, subset=["Risk_Level"]))
        st.caption(f"Showing **{len(show)}** of {len(df)} transactions")
        st.dataframe(styled, hide_index=True, width="stretch", height=420)

        d1, d2, _ = st.columns([1, 1, 2])
        excel_bytes = export_to_excel(df, policy, kpis)
        d1.download_button("⬇ Download Excel report", data=excel_bytes, type="primary", width="stretch",
                           file_name=f"SpendGuard_Report_{datetime.now():%Y%m%d_%H%M}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           on_click=lambda: log_event("EXPORT_EXCEL", role, ss.session_id,
                                                      {"rows": len(df), "sheets": 6}))
        d2.download_button("⬇ Download CSV", data=view.to_csv(index=False).encode("utf-8-sig"),
                           file_name="spendguard_filtered.csv", mime="text/csv", width="stretch",
                           on_click=lambda: log_event("EXPORT_CSV", role, ss.session_id, {"rows": len(view)}))

        st.markdown("---")
        section("Inspect a transaction", "Why was it flagged and what should happen next")
        flagged_ids = df.loc[df["Status"] != STATUS_COMPLIANT, "Transaction_ID"].tolist()
        if flagged_ids:
            tid = st.selectbox("Flagged transaction", flagged_ids, label_visibility="collapsed")
            row = df[df["Transaction_ID"] == tid].iloc[0]
            a, b = st.columns([1, 2], gap="large")
            with a:
                st.markdown(
                    f'<div class="sg-card"><div class="sg-kpi-label">{row["Transaction_ID"]} · {row["Date"]:%d %b %Y}'
                    f'</div><div class="sg-kpi-value">{fmt_kzt(row["Amount"]) if row["Currency"] == "KZT" else f"{row.Amount:,.0f} {row.Currency}"}</div>'
                    f'<div class="sg-kpi-sub">{row["Category"]} · {row["Department"]} · {row["Employee_ID"] or "—"}</div>'
                    f'<div style="margin-top:10px">{pill(row["Status"], STATUS_COLORS[row["Status"]])} '
                    f'{pill("Risk: " + row["Risk_Level"], RISK_COLORS[row["Risk_Level"]])}</div>'
                    f'<div class="sg-kpi-sub" style="margin-top:10px">Receipt: {"Yes" if row["Receipt_Available"] else "No"}'
                    f' · Approval: {"Yes" if row["Manager_Approval"] else "No"}<br>Purpose: {row["Business_Purpose"] or "—"}</div>'
                    f'</div>', unsafe_allow_html=True)
            with b:
                for part in str(row["Rule_Details"]).split(" | "):
                    rid, _, msg = part.partition(": ")
                    rule = policy["rules"].get(rid, {})
                    color = RISK_COLORS.get(rule.get("risk", "Review"), "#257de0")
                    st.markdown(
                        f'<div class="sg-rule" style="--c:{color}"><span class="rid">{rid}</span> · '
                        f'<b>{rule.get("name", "")}</b> &nbsp;{pill(rule.get("risk", ""), color)} '
                        f'{pill("Action: " + rule.get("action", ""), "#44546A")}<div class="rm">{msg}</div></div>',
                        unsafe_allow_html=True)
                next_step = ("Block payment and escalate to Internal Control." if row["Status"] == STATUS_VIOLATION
                             else "Request documents / manager approval before reimbursement.")
                st.caption(f"Recommended next step: {next_step}")
        else:
            st.success("No flagged transactions — everything complies with the policy.")

# ============================================================================
# TAB 3 — AI GOVERNANCE & REPORT
# ============================================================================
with tabs[2]:
    if df is None:
        need_data()
    else:
        payload = build_ai_payload(df, kpis, policy)

        # --- Схема архитектуры с текущим состоянием ---
        state_ai = "on" if ss.ai_result else "wait"
        state_block = "block" if ss.last_blocked else "wait"
        state_review = "on" if ss.review else "wait"
        gw_state = "block" if ss.last_blocked else ("on" if ss.ai_result else "wait")
        st.markdown(f"""
        <div class="sg-flow">
          <div class="sg-node on"><div class="h">📥 Excel Dataset</div><div class="d">{kpis['total_transactions']} expenses</div></div>
          <div class="sg-arrow">→</div>
          <div class="sg-node on"><div class="h">⚖️ Python Compliance Engine</div><div class="d">All financial checks without AI</div></div>
          <div class="sg-arrow">→</div>
          <div class="sg-node {gw_state}"><div class="h">🛡️ Governance Gateway</div><div class="d">Permissions &amp; privacy</div></div>
          <div class="sg-arrow">→</div>
          <div class="sg-node {state_ai}"><div class="h">🤖 AI API</div><div class="d">Anonymised summary → Draft</div></div>
          <div class="sg-arrow">→</div>
          <div class="sg-node {state_review}"><div class="h">👤 Manager Review</div><div class="d">Human final decision</div></div>
          <div class="sg-node {state_block}" style="flex:0 1 150px"><div class="h">⛔ Unauthorized</div><div class="d">AI request blocked</div></div>
        </div>""", unsafe_allow_html=True)
        st.write("")

        left, right = st.columns([1, 1], gap="large")
        with right:
            with st.container(key="card_payload"):
                section("What the AI receives", "Aggregated & anonymised — produced by governance.py")
                c1, c2, c3 = st.columns(3)
                c1.metric("Characters", f"{len(json.dumps(payload, ensure_ascii=False)):,}")
                c2.metric("Rule groups", len(payload["rule_triggers"]))
                c3.metric("Small groups hidden", payload["suppressed_small_groups"])
                with st.expander("Preview the exact JSON sent to the AI"):
                    st.json(payload, expanded=False)
                st.markdown("**Never sent to AI:** " + ", ".join(f"`{f}`" for f in gov["excluded_fields"])
                            + ", individual transactions.")
                st.markdown("**AI may:** " + "; ".join(gov["ai_allowed_tasks"]) + ".")
                st.markdown("**AI may not:** " + "; ".join(gov["ai_prohibited_tasks"]) + ".")

        with left:
            with st.container(key="card_gateway"):
                section("AI Governance Gateway", "All checks must pass before any request leaves the system")
                consent = st.checkbox("I authorise sending the anonymised summary (no personal data) to the AI provider")
                language = st.radio("Report language", ["English", "Русский"], horizontal=True)
                decision = authorize_ai_request(role, consent, True, payload, policy)
                st.markdown(checks_html(decision.checks), unsafe_allow_html=True)
                generate = st.button("🤖 Generate AI Analytical Report", type="primary", width="stretch")

        if generate:
            decision = authorize_ai_request(role, consent, True, payload, policy)
            ss.gateway = decision
            if not decision.approved:
                ss.last_blocked = [f"{c.code}: {c.message}" for c in decision.failed]
                log_event("AI_REQUEST_BLOCKED", role, ss.session_id,
                          {"failed_checks": [c.code for c in decision.failed]}, outcome="BLOCKED")
                st.rerun()
            else:
                ss.last_blocked = None
                payload_text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
                log_event("AI_REQUEST_APPROVED", role, ss.session_id,
                          {"payload_chars": len(payload_text),
                           "payload_sha256_16": file_fingerprint(payload_text.encode()), "language": language})
                with st.spinner("Generating analytical draft…"):
                    result = generate_report(decision.payload, language)
                ss.ai_result = result
                ss.ai_payload = decision.payload
                ss.ai_verification = verify_report_figures(result.text, decision.payload)
                ss.review = None
                ss.ai_generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                log_event("AI_REPORT_GENERATED", role, ss.session_id,
                          {"mode": result.mode, "provider": result.provider, "model": result.model,
                           "error": result.error, "figures_checked": ss.ai_verification["checked"],
                           "unverified_figures": ss.ai_verification["unverified"]},
                          outcome="OK" if result.mode == "live" else "FALLBACK")
                st.rerun()

        if ss.last_blocked:
            st.error("⛔ **AI Request Blocked** by the Governance Gateway. Nothing was sent to the AI provider.\n\n"
                     + "\n".join(f"- {x}" for x in ss.last_blocked))

        res = ss.ai_result
        if res is not None:
            st.markdown("---")
            section("AI Analytical Report")
            if res.mode == "live":
                meta = f"Generated by **{res.provider.title()} · {res.model}** at {ss.get('ai_generated_at', '')}"
            else:
                meta = f"Offline template (no AI) at {ss.get('ai_generated_at', '')}"
                if res.error:
                    meta += f" — reason: {res.error}"
            st.caption(meta)
            ver = ss.ai_verification
            v1, v2 = st.columns([3, 2])
            with v1:
                if ss.review and ss.review["decision"] == "Approve":
                    st.markdown(f'<div class="sg-approved">✅ APPROVED by {ss.review["reviewer"]} '
                                f'({ss.review["role"]}) on {ss.review["time"]}</div>', unsafe_allow_html=True)
                else:
                    st.markdown('<div class="sg-draft">📝 DRAFT — generated text requires human review and approval. '
                                'AI does not make final decisions.</div>', unsafe_allow_html=True)
            with v2:
                if ver["passed"]:
                    st.success(f"Figure check: all {ver['checked']} numbers match the engine's results.", icon="🔢")
                else:
                    st.warning("Figure check: numbers not found in the source data — verify manually: "
                               + ", ".join(ver["unverified"]), icon="⚠️")

            final_text = ss.review["text"] if ss.review else res.text
            with st.container(key="card_report"):
                st.markdown(final_text)

            st.markdown("---")
            section("👤 Human Review & Final Decision", "Non-standard cases require authorisation by a responsible employee")
            if not can_approve(role, policy):
                st.warning(f"Role **{role}** cannot approve reports. Switch to "
                           + " or ".join(gov["authorized_approver_roles"]) + " in the sidebar.")
            elif ss.review:
                st.info(f"Decision recorded: **{ss.review['decision']}** by {ss.review['reviewer']} · "
                        f"{ss.review['time']}" + (f" · Comment: {ss.review['comment']}" if ss.review["comment"] else ""))
            else:
                with st.form("review_form"):
                    edited = st.text_area("Edit the draft if needed (the reviewer is responsible for the final wording)",
                                          value=res.text, height=260)
                    r1, r2 = st.columns(2)
                    reviewer = r1.text_input("Reviewer name", placeholder="e.g. A. Sadykova")
                    choice = r2.radio("Decision", ["Approve", "Request changes", "Reject"], horizontal=True)
                    comment = st.text_input("Comment (optional)")
                    submitted = st.form_submit_button("Submit decision", type="primary")
                if submitted:
                    if not reviewer.strip():
                        st.error("Please enter the reviewer's name.")
                    else:
                        ss.review = {"decision": choice, "reviewer": reviewer.strip(), "role": role,
                                     "comment": comment.strip(), "text": edited,
                                     "time": datetime.now().strftime("%Y-%m-%d %H:%M")}
                        log_event("REPORT_REVIEWED", role, ss.session_id,
                                  {"decision": choice, "reviewer": reviewer.strip(),
                                   "edited_by_human": edited.strip() != res.text.strip(),
                                   "comment": comment.strip()},
                                  outcome="APPROVED" if choice == "Approve" else choice.upper())
                        st.rerun()

            if ss.review and ss.review["decision"] == "Approve":
                stamp = (f"# SpendGuard — Analytical Report\n\n"
                         f"*Period: {kpis['period_start']} — {kpis['period_end']} · Policy v{policy['version']}*\n\n"
                         f"**Status: APPROVED** by {ss.review['reviewer']} ({ss.review['role']}) on {ss.review['time']}  \n"
                         f"Source: {'AI draft (' + res.provider + ' · ' + res.model + ')' if res.mode == 'live' else 'Offline template'}"
                         f", reviewed and approved by a human.  \n"
                         f"All financial figures were calculated by the deterministic Python compliance engine.\n\n---\n\n")
                st.download_button("⬇ Download approved report (.md)", data=(stamp + ss.review["text"]).encode("utf-8"),
                                   file_name="SpendGuard_Approved_Report.md", mime="text/markdown", type="primary",
                                   on_click=lambda: log_event("EXPORT_REPORT", role, ss.session_id, {"format": "md"}))

# ============================================================================
# TAB 4 — POLICY & RULES
# ============================================================================
with tabs[3]:
    editor = role in gov.get("policy_editor_roles", [])
    st.caption(policy.get("disclaimer", ""))
    if editor:
        st.success("You can edit the policy for this session. Changes are applied without changing any code — "
                   "the rule engine reads limits from the policy.", icon="✏️")
    else:
        st.info("Read-only view. Only **Internal Control** may edit the policy (select the role in the sidebar). "
                "Permanent changes are made in `policy.json`.", icon="🔒")

    left, right = st.columns([1.3, 1], gap="large")
    with left:
        section("Expense categories & limits")
        cat_df = pd.DataFrame([{"Category": k, "Limit_KZT": v["limit"], "Receipt_Required": v["receipt_required"],
                                "Allowed": v["allowed"]} for k, v in policy["categories"].items()])
        cat_edit = st.data_editor(cat_df, hide_index=True, width="stretch", disabled=not editor,
                                  num_rows="dynamic" if editor else "fixed", key="cat_editor",
                                  column_config={"Limit_KZT": st.column_config.NumberColumn("Limit, ₸", min_value=0,
                                                                                            step=1000, format="localized")})
    with right:
        section("General rules")
        g = policy["general_rules"]
        daily = st.number_input("Daily meals limit, ₸", 0, 1_000_000, int(g["daily_meals_limit"]), 1000, disabled=not editor)
        monthly = st.number_input("Monthly taxi limit per employee, ₸", 0, 5_000_000,
                                  int(g["monthly_taxi_limit_per_employee"]), 5000, disabled=not editor)
        hr = st.number_input("High-risk overspending threshold, %", 0, 500, int(round(g["high_risk_overspending_pct"] * 100)),
                             5, disabled=not editor)
        big = st.number_input("Large expense approval threshold, ₸", 0, 10_000_000,
                              int(g["large_expense_approval_threshold"]), 10000, disabled=not editor)

    section("Compliance rules", "Each rule is deterministic Python logic in compliance.py — AI is not involved")
    rules_df = pd.DataFrame([{"Rule": k, "Name": v["name"], "Название": v.get("name_ru", ""), "Risk": v["risk"],
                              "Action": v["action"], "Enabled": v.get("enabled", True)}
                             for k, v in policy["rules"].items()])
    rules_edit = st.data_editor(rules_df, hide_index=True, width="stretch", key="rules_editor",
                                height=36 * (len(rules_df) + 1) + 4,
                                disabled=["Rule", "Name", "Название", "Risk", "Action"] if editor else True)

    b1, b2, b3, _ = st.columns([1.2, 1, 1, 1.5])
    if editor and b1.button("✔ Apply changes & re-run", type="primary", width="stretch"):
        new_policy = copy.deepcopy(policy)
        new_policy["categories"] = {
            str(r["Category"]).strip(): {"limit": float(r["Limit_KZT"]) if pd.notna(r["Limit_KZT"]) else 0.0, "receipt_required": bool(r["Receipt_Required"]),
                                         "allowed": bool(r["Allowed"])}
            for _, r in cat_edit.iterrows() if str(r["Category"]).strip() not in ("", "None", "nan")}
        new_policy["general_rules"] = {"daily_meals_limit": daily, "monthly_taxi_limit_per_employee": monthly,
                                       "high_risk_overspending_pct": hr / 100, "large_expense_approval_threshold": big}
        for _, r in rules_edit.iterrows():
            new_policy["rules"][r["Rule"]]["enabled"] = bool(r["Enabled"])
        changes = []
        for cat, cfg in new_policy["categories"].items():
            old = policy["categories"].get(cat)
            if old != cfg:
                changes.append(f"{cat}: {old} → {cfg}")
        for key, val in new_policy["general_rules"].items():
            if float(policy["general_rules"][key]) != float(val):
                changes.append(f"{key}: {policy['general_rules'][key]} → {val}")
        for rid, cfg in new_policy["rules"].items():
            if policy["rules"][rid].get("enabled", True) != cfg["enabled"]:
                changes.append(f"{rid} enabled → {cfg['enabled']}")
        new_policy["version"] = f"{policy['version'].split('-')[0]}-session"
        ss.policy = new_policy
        log_event("POLICY_CHANGED", role, ss.session_id, {"changes": changes or ["no changes"], "scope": "session"})
        if ss.file_bytes is not None and ss.results is not None:
            policy = new_policy
            run_analysis(role, log_upload=False)
        st.rerun()
    if editor and b2.button("↺ Reset to policy.json", width="stretch"):
        ss.policy = load_policy()
        log_event("POLICY_RESET", role, ss.session_id, {})
        if ss.results is not None:
            policy = ss.policy
            run_analysis(role, log_upload=False)
        st.rerun()
    b3.download_button("⬇ policy.json", data=json.dumps(policy, ensure_ascii=False, indent=2).encode("utf-8"),
                       file_name="policy.json", mime="application/json", width="stretch")

# ============================================================================
# TAB 5 — SIMULATOR
# ============================================================================
with tabs[4]:
    section("Expense Compliance Simulator", "Change the amount, category or documents — the same rule engine checks it live")
    left, right = st.columns([1, 1.3], gap="large")
    with left:
        with st.container(key="card_sim_inputs"):
            cats = list(policy["categories"].keys()) + ["Other (not in policy)"]
            cat = st.selectbox("Category", cats, index=cats.index("Hotel") if "Hotel" in cats else 0)
            amount = st.number_input("Actual expense, ₸", min_value=-100000, max_value=10_000_000, value=65000, step=1000)
            currency = st.selectbox("Currency", ["KZT", "USD", "EUR", "RUB"])
            receipt = st.checkbox("Supporting receipt provided", value=True)
            approval = st.checkbox("Manager approval obtained", value=False)
            purpose = st.checkbox("Business purpose specified", value=True)
    with right:
        sim_cat = "Gym Membership" if cat.startswith("Other") else cat
        r = check_single_expense(sim_cat, amount, receipt, approval, purpose, policy, currency)
        limit = r["Policy_Limit"]
        excess_pct = r["Excess_Pct"]
        m = st.columns(2) + st.columns(2)
        m[0].markdown(kpi_card("Policy limit", fmt_kzt(limit) if pd.notna(limit) else "—", "", NAVY, True),
                      unsafe_allow_html=True)
        m[1].markdown(kpi_card("Excess amount", fmt_kzt(r["Excess_Amount"]), "", "#f18a59", True), unsafe_allow_html=True)
        m[2].markdown(kpi_card("Overspending", f"{excess_pct:.1%}" if pd.notna(excess_pct) else "—", "", "#fbb315", True),
                      unsafe_allow_html=True)
        risk = r["Risk_Level"]
        m[3].markdown(kpi_card("Risk level · Status", risk.upper(), r["Status"], RISK_COLORS[risk], True),
                      unsafe_allow_html=True)
        st.write("")
        if pd.notna(limit) and limit > 0 and currency == "KZT" and amount > 0:
            share = min(amount / limit, 2.0)
            color = RISK_COLORS["Compliant"] if amount <= limit else (
                RISK_COLORS["High"] if excess_pct > policy["general_rules"]["high_risk_overspending_pct"] else RISK_COLORS["Medium"])
            st.markdown(f'<div class="sg-kpi-sub">Amount vs limit ({amount / limit:.0%})</div>'
                        f'<div class="sg-bar"><div style="width:{share / 2 * 100:.1f}%;background:{color}"></div>'
                        f'<div style="position:absolute;left:50%;top:-3px;height:18px;border-left:2px dashed {NAVY}"></div></div>'
                        f'<div class="sg-kpi-sub" style="display:flex;justify-content:space-between"><span>0</span>'
                        f'<span>limit {fmt_kzt(limit)}</span><span>2× limit</span></div>', unsafe_allow_html=True)
            if amount > limit:
                st.latex(rf"\text{{Excess}} = {amount:,.0f} - {limit:,.0f} = {amount - limit:,.0f}\ \text{{KZT}}".replace(",", r"\,"))
                frac = rf"\frac{{{amount - limit:,.0f}}}{{{limit:,.0f}}}".replace(",", r"\,")
                st.latex(rf"\text{{Excess}}\,\% = {frac} = {excess_pct * 100:.1f}\%")
        if r["Triggered_Rules"]:
            for part in r["Rule_Details"].split(" | "):
                rid, _, msg = part.partition(": ")
                rule = policy["rules"][rid]
                color = RISK_COLORS[rule["risk"]]
                st.markdown(f'<div class="sg-rule" style="--c:{color}"><span class="rid">{rid}</span> · <b>{rule["name"]}</b> '
                            f'{pill(rule["risk"], color)} {pill(rule["action"], "#44546A")}<div class="rm">{msg}</div></div>',
                            unsafe_allow_html=True)
        else:
            st.success("✅ Compliant — the expense meets all policy requirements.")

# ============================================================================
# TAB 6 — AUDIT LOG
# ============================================================================
with tabs[5]:
    section("Audit Log", "Every action is recorded in logs/audit_log.jsonl — no personal or transaction data is stored")
    log = read_log()
    if log.empty:
        st.info("The audit log is empty — actions will appear here.")
    else:
        mine = st.toggle("Only this session", value=True)
        view = log[log["session_id"] == ss.session_id] if mine else log
        a, b, c, d = st.columns(4)
        a.metric("Events", len(view))
        b.metric("Analyses run", int((view["event"] == "COMPLIANCE_ANALYSIS").sum()))
        c.metric("AI requests blocked", int((view["event"] == "AI_REQUEST_BLOCKED").sum()))
        d.metric("Reports approved", int((view["outcome"] == "APPROVED").sum()))
        events = st.multiselect("Event type", sorted(view["event"].unique()))
        if events:
            view = view[view["event"].isin(events)]
        st.dataframe(view, hide_index=True, width="stretch", height=380,
                     column_config={"details": st.column_config.TextColumn("details", width="large")})
        st.download_button("⬇ Download audit log (CSV)", data=view.to_csv(index=False).encode("utf-8-sig"),
                           file_name="spendguard_audit_log.csv", mime="text/csv")

st.markdown(
    '<div style="text-align:center;color:#8A98AD;font-size:.78rem;margin-top:2.5rem">'
    'SpendGuard v1.0 · Financial calculations are performed by deterministic Python rules · '
    'AI is used only for narrative interpretation of anonymised KPIs · Fictional demo data</div>',
    unsafe_allow_html=True)
