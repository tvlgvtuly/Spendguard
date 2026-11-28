"""
audit_log.py — журнал действий программы (Audit Trail).

Каждое важное действие записывается в logs/audit_log.jsonl (одна строка = одно событие, формат JSON):
  загрузка файла, валидация, запуск проверки, запрос к AI (разрешён / заблокирован),
  генерация отчёта, решение руководителя, экспорт.

В журнал НЕ записываются персональные данные и сами транзакции —
только тип события, роль пользователя, время и технические детали.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent


def _log_path() -> Path:
    log_dir = Path(os.getenv("SPENDGUARD_LOG_DIR", BASE_DIR / "logs"))
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "audit_log.jsonl"


def file_fingerprint(content: bytes) -> str:
    """SHA-256 хэш файла: позволяет доказать, какой именно файл проверялся, не храня его содержимое."""
    return hashlib.sha256(content).hexdigest()[:16]


def log_event(event: str, role: str = "System", session_id: str = "-", details: dict | None = None,
              outcome: str = "OK") -> dict:
    """Добавляет запись в журнал и возвращает её."""
    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "session_id": session_id,
        "role": role,
        "event": event,
        "outcome": outcome,
        "details": details or {},
    }
    with open(_log_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return record


def read_log(limit: int | None = None) -> pd.DataFrame:
    """Читает журнал в таблицу (последние события сверху)."""
    path = _log_path()
    columns = ["timestamp", "session_id", "role", "event", "outcome", "details"]
    if not path.exists():
        return pd.DataFrame(columns=columns)
    records = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                rec["details"] = json.dumps(rec.get("details", {}), ensure_ascii=False)
                records.append(rec)
            except json.JSONDecodeError:
                continue
    df = pd.DataFrame(records, columns=columns)
    df = df.iloc[::-1].reset_index(drop=True)
    return df.head(limit) if limit else df
