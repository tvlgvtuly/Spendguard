"""
validation.py — проверка правильности исходных данных (Data Validation).

Что делает модуль:
1. Загружает Excel (.xlsx) или CSV (.csv).
2. Приводит названия колонок к стандарту (например, "Amount, KZT" -> "Amount").
3. Проверяет, что есть все обязательные колонки.
4. Приводит типы: сумма -> число, дата -> дата, "Yes/No" -> True/False.
5. Для каждой строки записывает найденные проблемы в колонку Data_Issues.
   Позже compliance.py превратит их в нарушение R12.

AI здесь не используется — только детерминированные правила Python.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
POLICY_PATH = BASE_DIR / "policy.json"

# Без этих колонок проверку провести невозможно
REQUIRED_COLUMNS = ["Transaction_ID", "Employee_ID", "Date", "Category", "Amount"]

# Эти колонки желательны; если их нет — подставляем значение по умолчанию и предупреждаем
OPTIONAL_COLUMNS = {
    "Department": "Unknown",
    "Currency": "KZT",
    "Receipt_Available": "No",
    "Receipt_ID": "",
    "Business_Purpose": "",
    "Manager_Approval": "No",
}

STANDARD_COLUMNS = REQUIRED_COLUMNS[:2] + ["Department"] + REQUIRED_COLUMNS[2:] + [
    "Currency", "Receipt_Available", "Receipt_ID", "Business_Purpose", "Manager_Approval",
]

# Синонимы названий колонок (ключи — в "нормализованном" виде: нижний регистр, без пробелов)
COLUMN_ALIASES = {
    "transaction_id": "Transaction_ID", "id": "Transaction_ID", "transaction": "Transaction_ID",
    "employee_id": "Employee_ID", "employee": "Employee_ID", "emp_id": "Employee_ID",
    "department": "Department", "dept": "Department",
    "date": "Date", "expense_date": "Date",
    "category": "Category", "expense_category": "Category",
    "amount": "Amount", "amount_kzt": "Amount", "sum": "Amount",
    "currency": "Currency",
    "receipt_available": "Receipt_Available", "receipt": "Receipt_Available",
    "receipt_id": "Receipt_ID", "receipt_number": "Receipt_ID",
    "business_purpose": "Business_Purpose", "purpose": "Business_Purpose",
    "manager_approval": "Manager_Approval", "approval": "Manager_Approval", "approved": "Manager_Approval",
}

TRUE_VALUES = {"yes", "y", "true", "1", "да", "approved", "+"}
FALSE_VALUES = {"no", "n", "false", "0", "нет", "", "-", "nan", "none"}


@dataclass
class ValidationResult:
    """Результат валидации файла."""
    df: pd.DataFrame | None
    errors: list[str] = field(default_factory=list)      # критичные — анализ невозможен
    warnings: list[str] = field(default_factory=list)    # некритичные — анализ продолжается
    rows_total: int = 0
    rows_with_issues: int = 0

    @property
    def is_valid(self) -> bool:
        return not self.errors and self.df is not None


def load_policy(path: str | Path = POLICY_PATH) -> dict:
    """Читает корпоративную политику из policy.json."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _normalize_name(name: str) -> str:
    name = str(name).strip().lower()
    name = re.sub(r"[,\.\(\)₸]", " ", name)
    name = re.sub(r"\s+", "_", name.strip())
    return name


def standardize_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Переименовывает колонки в стандартные названия."""
    renamed = {}
    notes = []
    for col in df.columns:
        key = _normalize_name(col)
        target = COLUMN_ALIASES.get(key)
        if target and target not in renamed.values():
            renamed[col] = target
            if col != target:
                notes.append(f"Column '{col}' recognised as '{target}'.")
    return df.rename(columns=renamed), notes


def parse_bool(value) -> bool | None:
    """'Yes'/'No'/'Да'/1/0 -> True/False. Непонятное значение -> None."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return False
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    return None


def read_file(file, filename: str | None = None) -> pd.DataFrame:
    """Читает загруженный файл (путь или объект Streamlit UploadedFile)."""
    name = (filename or getattr(file, "name", None) or str(file)).lower()
    if name.endswith(".csv"):
        raw = file.read() if hasattr(file, "read") else Path(file).read_bytes()
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        for enc in ("utf-8-sig", "cp1251"):
            try:
                return pd.read_csv(io.BytesIO(raw), sep=None, engine="python", encoding=enc, dtype=str)
            except UnicodeDecodeError:
                continue
        raise ValueError("Could not decode CSV file (expected UTF-8 or Windows-1251).")
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        return pd.read_excel(file, dtype=object)
    raise ValueError("Unsupported file format. Please upload .xlsx or .csv.")


def validate_dataframe(raw: pd.DataFrame) -> ValidationResult:
    """Главная функция: проверяет и очищает таблицу расходов."""
    result = ValidationResult(df=None)

    if raw is None or raw.empty:
        result.errors.append("The file is empty — no expense records found.")
        return result

    df = raw.copy()
    df = df.dropna(how="all")                        # убираем полностью пустые строки
    df, notes = standardize_columns(df)
    result.warnings.extend(notes)

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        result.errors.append(
            "Missing required columns: " + ", ".join(missing)
            + ". Expected at least: " + ", ".join(REQUIRED_COLUMNS) + "."
        )
        return result

    for col, default in OPTIONAL_COLUMNS.items():
        if col not in df.columns:
            df[col] = default
            result.warnings.append(f"Optional column '{col}' not found — default value '{default}' used.")

    df = df.reset_index(drop=True)
    issues: list[list[str]] = [[] for _ in range(len(df))]

    # --- Текстовые поля ---
    for col in ["Transaction_ID", "Employee_ID", "Department", "Category", "Currency",
                "Receipt_ID", "Business_Purpose"]:
        df[col] = df[col].apply(lambda v: "" if pd.isna(v) else str(v).strip())
    df["Currency"] = df["Currency"].str.upper().replace("", "KZT").replace("₸", "KZT")
    df["Department"] = df["Department"].replace("", "Unknown")

    # --- Сумма ---
    def to_number(v):
        if pd.isna(v) or str(v).strip() == "":
            return float("nan")
        text = str(v).replace("\u00a0", "").replace(" ", "").replace("₸", "")
        if text.count(",") == 1 and "." not in text:
            text = text.replace(",", ".")
        else:
            text = text.replace(",", "")
        try:
            return float(text)
        except ValueError:
            return float("nan")

    df["Amount"] = df["Amount"].apply(to_number)

    # --- Дата ---
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce", format="mixed")

    # --- Логические поля ---
    for col in ["Receipt_Available", "Manager_Approval"]:
        parsed = df[col].apply(parse_bool)
        for i, val in enumerate(parsed):
            if val is None:
                issues[i].append(f"{col}: unrecognised value '{df.at[i, col]}'")
        df[col] = parsed.fillna(False).astype(bool)

    # --- Построчные проверки ---
    for i, row in df.iterrows():
        if row["Transaction_ID"] == "":
            issues[i].append("Transaction_ID is missing")
        if row["Employee_ID"] == "":
            issues[i].append("Employee_ID is missing")
        if row["Category"] == "":
            issues[i].append("Category is missing")
        if pd.isna(row["Amount"]):
            issues[i].append("Amount is missing or not a number")
        if pd.isna(row["Date"]):
            issues[i].append("Date is missing or invalid")

    dup_ids = df["Transaction_ID"].ne("") & df["Transaction_ID"].duplicated(keep="first")
    for i in df.index[dup_ids]:
        issues[i].append(f"Transaction_ID '{df.at[i, 'Transaction_ID']}' is not unique")

    df["Data_Issues"] = ["; ".join(x) for x in issues]

    extra = [c for c in df.columns if c not in STANDARD_COLUMNS + ["Data_Issues"]]
    df = df[STANDARD_COLUMNS + ["Data_Issues"] + extra]

    result.df = df
    result.rows_total = len(df)
    result.rows_with_issues = int((df["Data_Issues"] != "").sum())
    if result.rows_with_issues:
        result.warnings.append(
            f"{result.rows_with_issues} row(s) contain data quality issues — they will be flagged by rule R12."
        )
    return result


def load_and_validate(file, filename: str | None = None) -> ValidationResult:
    """Читает файл и сразу валидирует его."""
    try:
        raw = read_file(file, filename)
    except Exception as exc:  # noqa: BLE001 — показываем пользователю понятную ошибку
        return ValidationResult(df=None, errors=[f"Could not read the file: {exc}"])
    return validate_dataframe(raw)
