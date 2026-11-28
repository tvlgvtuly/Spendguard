"""
generate_sample_data.py — создаёт демонстрационный набор корпоративных расходов.

Компания вымышленная, все данные синтетические — реальная конфиденциальная информация не используется.
150 операций за январь–март 2026 года, из них специально заложены нарушения:
  ~126 соответствуют политике, ~14 требуют проверки, ~10 — нарушения.

Запуск:  python data/generate_sample_data.py
Создаёт: data/sample_expenses.xlsx, data/sample_expenses.csv, data/test_data_errors.xlsx
"""

from __future__ import annotations

import random
from pathlib import Path

import pandas as pd

OUT_DIR = Path(__file__).resolve().parent
random.seed(42)

DEPARTMENTS = {
    "Sales": [f"EMP{i:02d}" for i in range(1, 10)],
    "Marketing": [f"EMP{i:02d}" for i in range(10, 16)],
    "Operations": [f"EMP{i:02d}" for i in range(16, 23)],
    "Administration": [f"EMP{i:02d}" for i in range(23, 27)],
    "Finance": [f"EMP{i:02d}" for i in range(27, 30)],
    "IT": [f"EMP{i:02d}" for i in range(30, 34)],
}
EMP_DEPT = {e: d for d, emps in DEPARTMENTS.items() for e in emps}
EMPLOYEES = list(EMP_DEPT)

# (категория, вес, диапазон суммы внутри лимита)
CATEGORIES = [
    ("Taxi", 30, (2500, 9500)),
    ("Meals", 25, (4000, 12000)),
    ("Hotel", 12, (22000, 48000)),
    ("Flight", 8, (45000, 140000)),
    ("Office Supplies", 12, (3000, 28000)),
    ("Entertainment", 6, (12000, 38000)),
]
PURPOSES = {
    "Taxi": ["Client meeting", "Airport transfer", "Visit to partner office", "Bank visit"],
    "Meals": ["Business lunch with client", "Team working lunch", "Lunch during business trip"],
    "Hotel": ["Business trip to Astana", "Business trip to Shymkent", "Conference accommodation"],
    "Flight": ["Business trip to Astana", "Business trip to Aktobe", "Industry conference"],
    "Office Supplies": ["Printer cartridges", "Stationery for department", "Presentation materials"],
    "Entertainment": ["Client dinner", "Partner reception", "Corporate client event"],
}

WORKDAYS = [d for d in pd.bdate_range("2026-01-05", "2026-03-31")]
_receipt_counter = 1000


def next_receipt() -> str:
    global _receipt_counter
    _receipt_counter += 1
    return f"R-{_receipt_counter}"


def make_row(emp=None, category=None, amount=None, date=None, receipt=True, approval=None,
             purpose=None, currency="KZT", receipt_id=None):
    emp = random.choice(EMPLOYEES) if emp is None else emp
    if category is None:
        names, weights = zip(*[(c, w) for c, w, _ in CATEGORIES])
        category = random.choices(names, weights=weights)[0]
    if amount is None:
        lo, hi = next(r for c, _, r in CATEGORIES if c == category)
        amount = round(random.randint(lo, hi) / 500) * 500
    date = date or random.choice(WORKDAYS)
    if approval is None:
        approval = True if amount >= 100000 else random.random() < 0.6
    if purpose is None:
        purpose = random.choice(PURPOSES.get(category, ["Business need"]))
    return {
        "Employee_ID": emp, "Department": EMP_DEPT.get(emp, "Unknown"), "Date": date,
        "Category": category, "Amount": amount, "Currency": currency,
        "Receipt_Available": "Yes" if receipt else "No",
        "Receipt_ID": receipt_id if receipt_id is not None else (next_receipt() if receipt else ""),
        "Business_Purpose": purpose, "Manager_Approval": "Yes" if approval else "No",
    }


def build_dataset() -> pd.DataFrame:
    rows = []
    feb_days = [d for d in WORKDAYS if d.month == 2]

    # --- 11 поездок на такси одного сотрудника в феврале (99 000 ₸ — ещё в рамках лимита) ---
    for d in feb_days[:11]:
        rows.append(make_row("EMP04", "Taxi", 9000, d, purpose="Daily client visits"))

    # --- Обычные корректные операции ---
    filler_staff = [e for e in EMPLOYEES if e != "EMP04"]   # EMP04 уже почти исчерпал лимит на такси
    while len(rows) < 121:   # ещё 4 корректные строки ниже — оригиналы для дубликатов (+1 обед в R07)
        rows.append(make_row(random.choice(filler_staff)))

    # --- Основа для дубликатов (корректные оригиналы) ---
    originals = [make_row("EMP02", "Hotel", 42000, WORKDAYS[20]),
                 make_row("EMP11", "Meals", 9500, WORKDAYS[33]),
                 make_row("EMP18", "Office Supplies", 21000, WORKDAYS[47]),
                 make_row("EMP25", "Taxi", 6500, WORKDAYS[51])]
    rows.extend(originals)

    # ================= REVIEW (14) =================
    rows += [
        make_row("EMP03", "Taxi", 11000),                                   # R01 +10%
        make_row("EMP12", "Meals", 17000),                                  # R01 +13%
        make_row("EMP24", "Office Supplies", 33000),                        # R01 +10%
        make_row("EMP05", "Hotel", 65000),                                  # R02 +30% (пример из проекта)
        make_row("EMP13", "Entertainment", 55000),                          # R02 +37.5%
        make_row("EMP19", "Meals", 22000),                                  # R02 +46.7%
        make_row("EMP06", "Taxi", 7000, receipt=False),                     # R03
        make_row("EMP20", "Hotel", 38000, receipt=False),                   # R03
        make_row("EMP16", "Flight", 120000, approval=False),                # R09
        make_row("EMP07", "Office Supplies", 14000, purpose=""),            # R10
        make_row("EMP31", "Gym Membership", 18000, purpose="Fitness"),      # R11
        make_row("", "Taxi", 5500, purpose="Airport transfer"),             # R12 (нет Employee_ID)
        make_row("EMP08", "Flight", 450, currency="USD", purpose="Conference in Dubai"),  # R13
    ]
    # R07: два обеда в один день (14 000 + 13 000 = 27 000 > 25 000)
    d = WORKDAYS[40]
    rows += [make_row("EMP14", "Meals", 14000, d), make_row("EMP14", "Meals", 13000, d)]

    # ================= VIOLATIONS (10) =================
    rows += [
        make_row("EMP09", "Alcohol", 25000, purpose="Client dinner"),       # R04
        make_row("EMP15", "Alcohol", 32000, purpose="Team celebration"),    # R04
        make_row("EMP21", "Personal Expenses", 45000, purpose="Phone purchase"),  # R04
        make_row("EMP26", "Personal Expenses", 12000, purpose="Gift"),      # R04
        make_row("EMP22", "Taxi", -4500, purpose="Refund correction"),      # R06
        make_row("EMP30", "Office Supplies", 0, purpose="Stationery"),      # R06
        make_row("EMP04", "Taxi", 9000, feb_days[12], purpose="Daily client visits"),  # R08: 108 000 ₸ за месяц
    ]
    # R05: повторная подача тех же чеков
    for o in originals[:3]:
        rows.append(dict(o))

    return pd.DataFrame(rows)


def finalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values("Date", kind="stable").reset_index(drop=True)
    df.insert(0, "Transaction_ID", [f"TXN-{i:04d}" for i in range(1, len(df) + 1)])
    df["Date"] = pd.to_datetime(df["Date"]).dt.date
    return df


def build_error_dataset() -> pd.DataFrame:
    """Небольшой файл с ошибками в данных — для демонстрации валидации."""
    return pd.DataFrame([
        {"ID": "E001", "Employee": "EMP01", "Department": "Sales", "Date": "2026-02-03", "Category": "Taxi",
         "Amount, KZT": "8 000", "Currency": "KZT", "Receipt": "Yes", "Receipt_ID": "R-1", "Business_Purpose": "Client meeting", "Manager_Approval": "No"},
        {"ID": "E002", "Employee": "EMP02", "Department": "Sales", "Date": "not a date", "Category": "Hotel",
         "Amount, KZT": "65000", "Currency": "KZT", "Receipt": "Yes", "Receipt_ID": "R-2", "Business_Purpose": "Trip", "Manager_Approval": "No"},
        {"ID": "E003", "Employee": "EMP03", "Department": "Marketing", "Date": "2026-02-05", "Category": "Meals",
         "Amount, KZT": "abc", "Currency": "KZT", "Receipt": "Maybe", "Receipt_ID": "R-3", "Business_Purpose": "Lunch", "Manager_Approval": "No"},
        {"ID": "E003", "Employee": "", "Department": "Marketing", "Date": "2026-02-06", "Category": "",
         "Amount, KZT": "7000", "Currency": "KZT", "Receipt": "No", "Receipt_ID": "", "Business_Purpose": "", "Manager_Approval": "No"},
        {"ID": "E005", "Employee": "EMP05", "Department": "IT", "Date": "2026-02-07", "Category": "Alcohol",
         "Amount, KZT": "25000", "Currency": "KZT", "Receipt": "Yes", "Receipt_ID": "R-5", "Business_Purpose": "Party", "Manager_Approval": "No"},
    ])


if __name__ == "__main__":
    data = finalize(build_dataset())
    data.to_excel(OUT_DIR / "sample_expenses.xlsx", index=False, sheet_name="Expense_Data")
    data.to_csv(OUT_DIR / "sample_expenses.csv", index=False, encoding="utf-8-sig")
    build_error_dataset().to_excel(OUT_DIR / "test_data_errors.xlsx", index=False)
    print(f"Created {len(data)} transactions -> {OUT_DIR}")
