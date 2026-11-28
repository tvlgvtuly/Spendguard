"""Общие настройки тестов: путь к проекту, политика, конструктор тестовых операций."""

import copy
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from validation import load_policy  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_log(tmp_path, monkeypatch):
    """Тесты пишут журнал во временную папку, а не в logs/."""
    monkeypatch.setenv("SPENDGUARD_LOG_DIR", str(tmp_path / "logs"))


@pytest.fixture
def policy():
    return copy.deepcopy(load_policy(ROOT / "policy.json"))


def make_tx(**overrides) -> dict:
    """Корректная операция по умолчанию; поля можно переопределить."""
    row = {
        "Transaction_ID": "T1", "Employee_ID": "EMP01", "Department": "Sales",
        "Date": pd.Timestamp("2026-02-02"), "Category": "Taxi", "Amount": 8000.0, "Currency": "KZT",
        "Receipt_Available": True, "Receipt_ID": "R-1", "Business_Purpose": "Client meeting",
        "Manager_Approval": False, "Data_Issues": "",
    }
    row.update(overrides)
    return row


def frame(*rows) -> pd.DataFrame:
    return pd.DataFrame(list(rows))
