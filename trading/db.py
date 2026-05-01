from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

from trading.models import MarketEvent

SCHEMA_PATH = Path(__file__).with_name('schema.sql')


def utc_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


class TradingDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA foreign_keys = ON')

    def close(self) -> None:
        self.conn.close()

    def initialize(self) -> None:
        self.conn.executescript(SCHEMA_PATH.read_text(encoding='utf-8'))
        self.conn.commit()

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        cur = self.conn.execute(sql, tuple(params))
        self.conn.commit()
        return cur

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> None:
        self.conn.executemany(sql, seq)
        self.conn.commit()

    def fetchone(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        return self.conn.execute(sql, tuple(params)).fetchone()

    def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        return list(self.conn.execute(sql, tuple(params)).fetchall())

    @contextmanager
    def transaction(self):
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def get_paused(self) -> bool:
        row = self.fetchone("SELECT value FROM service_state WHERE key='paused'")
        return (row['value'] == 'true') if row else False

    def set_paused(self, paused: bool) -> None:
        self.execute(
            "INSERT INTO service_state(key, value, updated_at) VALUES('paused', ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            ('true' if paused else 'false', utc_now()),
        )

    def add_risk_event(self, severity: str, event_type: str, message: str, symbol: str | None = None, context: dict[str, Any] | None = None) -> int:
        cur = self.execute(
            'INSERT INTO risk_events(created_at, severity, event_type, symbol, message, context_json) VALUES(?,?,?,?,?,?)',
            (utc_now(), severity, event_type, symbol, message, json.dumps(context or {})),
        )
        return int(cur.lastrowid)

    def add_operator_action(self, source: str, action: str, payload: dict[str, Any] | None = None) -> int:
        cur = self.execute(
            'INSERT INTO operator_actions(created_at, source, action, payload_json) VALUES(?,?,?,?)',
            (utc_now(), source, action, json.dumps(payload or {})),
        )
        return int(cur.lastrowid)

    def add_engine_run(self, mode: str, event_source: str, symbols: list[str], status: str = 'started', notes: dict[str, Any] | None = None) -> int:
        cur = self.execute(
            'INSERT INTO engine_runs(started_at, mode, event_source, status, symbols_json, notes_json) VALUES(?,?,?,?,?,?)',
            (utc_now(), mode, event_source, status, json.dumps(symbols), json.dumps(notes or {})),
        )
        return int(cur.lastrowid)

    def complete_engine_run(self, run_id: int, status: str, notes: dict[str, Any] | None = None) -> None:
        self.execute(
            'UPDATE engine_runs SET completed_at=?, status=?, notes_json=? WHERE id=?',
            (utc_now(), status, json.dumps(notes or {}), run_id),
        )

    def add_market_event(self, event: MarketEvent, engine_run_id: int | None = None) -> int:
        cur = self.execute(
            'INSERT INTO market_events(engine_run_id, sequence_num, symbol, event_type, price, event_time, source, payload_json) VALUES(?,?,?,?,?,?,?,?)',
            (
                engine_run_id,
                int(event.sequence),
                event.symbol,
                event.event_type,
                float(event.price),
                event.event_time,
                event.source,
                json.dumps(event.payload or {}),
            ),
        )
        return int(cur.lastrowid)


def init_db(path: str | Path) -> TradingDB:
    db = TradingDB(path)
    db.initialize()
    return db
