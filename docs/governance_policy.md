# SpendGuard — AI Governance Policy

**Document version:** 1.0  **Effective date:** 1 January 2026  **Owner:** Internal Control Department
**Applies to:** SpendGuard — Automated Corporate Expense Compliance System (fictional demo company *Steppe Trade LLP*)

---

## 1. Purpose

This policy defines how artificial intelligence (AI) may and may not be used inside SpendGuard.
Its goal is to get the benefit of AI-written analysis while making sure that:

- financial results are **accurate and reproducible**;
- **personal and confidential data** never leaves the company;
- **people, not AI, make financial decisions**;
- every use of AI can be **traced and audited**.

## 2. Two different uses of AI

| | AI during development | AI inside the program |
|---|---|---|
| **What it does** | Helps write Python code, fix errors, explain programming, write tests | Writes a draft analytical conclusion, interprets ready KPIs, suggests control measures |
| **Status** | Permitted by the course instructor | Permitted only under the controls of this policy |
| **Financial calculations** | — | **Not allowed.** All calculations are done by deterministic Python code |

## 3. Core principles

1. **Calculations without AI.** Limits, excess amounts, risk levels, KPIs and totals are calculated by the rule engine (`compliance.py`, `analytics.py`). The same input always gives the same result.
2. **Data minimisation.** AI receives only an aggregated, anonymised summary (`governance.build_ai_payload`).
3. **Least privilege.** Only authorised roles may send data to AI or approve its output.
4. **Human-in-the-loop.** AI output is a **DRAFT**. A Finance Manager or Internal Control officer reviews, may edit, and approves or rejects it.
5. **Transparency.** The user can preview the exact JSON that will be sent to AI.
6. **Accountability.** Every request, block, generation and decision is recorded in the audit log.
7. **Fail-safe.** If AI is unavailable, the system keeps working (offline template, clearly labelled as not AI-generated).

## 4. Data classification

| Class | Examples | May be sent to AI? |
|---|---|---|
| **Restricted – personal / identifying** | Employee_ID, Employee_Name, Receipt_ID, Transaction_ID, e-mail, phone, IIN | **Never** |
| **Confidential – free text** | Business_Purpose (may contain names or personal details) | **Never** |
| **Internal – transaction level** | Individual expense lines | **Never** |
| **Internal – aggregated** | KPIs, counts per rule, totals per department / category / month (groups ≥ 3 transactions) | Yes, after gateway approval |
| **Public** | Policy limits, rule names | Yes |

Groups with fewer than **3** transactions (`min_group_size`) are removed from the summary so that no individual can be identified from a small group.

## 5. AI Governance Gateway (technical controls)

Before any request leaves the system, `governance.authorize_ai_request` must pass **all** checks:

| Code | Check | Blocks the request when… |
|---|---|---|
| G1 | Financial calculations completed without AI | the compliance analysis has not been run |
| G2 | AI usage enabled by policy | `ai_enabled` is `false` in `policy.json` |
| G3 | User role authorised | role is not *Finance Manager* or *Internal Control* |
| G4 | Data-sharing consent confirmed | the user has not ticked the consent box |
| G5 | Personal data excluded | the PII scanner finds IDs, e-mails, phones, IIN, receipt numbers or excluded fields |
| G6 | Payload size within limit | the summary exceeds `max_payload_chars` |

If any check fails, the request is **blocked**, nothing is sent, and an `AI_REQUEST_BLOCKED` event is logged.

## 6. Controls on AI output

- The system prompt forbids recalculating or inventing numbers, identifying individuals and making decisions.
- **Figure verification:** every number ≥ 100 and every percentage in the AI text is compared with the source summary (`verify_report_figures`). Unmatched numbers are shown to the reviewer as “unverified”.
- The report is labelled **DRAFT** until a human approves it.

## 7. Roles and authorisation matrix

| Action | Analyst | Finance Manager | Internal Control |
|---|:-:|:-:|:-:|
| Upload data and run compliance analysis | ✅ | ✅ | ✅ |
| View dashboard, export Excel | ✅ | ✅ | ✅ |
| Send anonymised summary to AI | ❌ | ✅ | ✅ |
| Approve / reject AI report | ❌ | ✅ | ✅ |
| Edit expense policy (session) | ❌ | ❌ | ✅ |

## 8. Permitted and prohibited uses of AI

**Permitted:** interpreting KPIs already calculated by Python; writing a draft analytical conclusion; suggesting financial control measures.

**Prohibited:** performing or changing financial calculations; making final approval or rejection decisions; receiving personal or transaction-level data; accusing specific employees of misconduct.

## 9. Audit trail

`logs/audit_log.jsonl` stores: timestamp, session, role, event, outcome and technical details
(file fingerprint SHA-256, payload size and fingerprint, AI provider/model, failed checks, reviewer decision).
It **does not** store expense lines or personal data.

Logged events: `FILE_UPLOADED`, `DATA_VALIDATION`, `COMPLIANCE_ANALYSIS`, `AI_REQUEST_APPROVED`,
`AI_REQUEST_BLOCKED`, `AI_REPORT_GENERATED`, `REPORT_REVIEWED`, `POLICY_CHANGED`, `POLICY_RESET`, `EXPORT_*`.

## 10. Risk register (AI-specific)

| Risk | Control |
|---|---|
| AI “hallucinates” financial figures | Calculations without AI; figure verification; human approval |
| Leakage of personal data to an external provider | Aggregation, excluded fields, small-group suppression, PII scanner (G5) |
| Unauthorised use of AI | Role check (G3), consent (G4), audit log |
| Over-reliance on AI conclusions | DRAFT label, mandatory human decision, reviewer can edit text |
| Provider outage | Offline template, clearly labelled |
| API key exposure | Key stored only in `.env`, excluded by `.gitignore`, never shown in UI |

## 11. Incident handling

If personal data is suspected to have been sent to AI: stop AI use (`ai_enabled: false`), notify Internal Control, review the audit log for the affected session, and document corrective actions.

## 12. Review

This policy is reviewed every 12 months or after any significant change to the system or AI provider.
