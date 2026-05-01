from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

import yfinance as yf

from trading.config import TradingConfig
from trading.db import TradingDB
from trading.models import MarketEvent


@dataclass
class MarketSnapshot:
    symbol: str
    price: float
    as_of: str


class MarketDataProvider(Protocol):
    def get_latest_price(self, symbol: str) -> float: ...
    def get_recent_closes(self, symbol: str, interval: str, lookback_bars: int) -> list[float]: ...
    def get_recent_volumes(self, symbol: str, interval: str, lookback_bars: int) -> list[float]: ...


class MarketEventStream(Protocol):
    def next_events(self, symbols: list[str]) -> list[MarketEvent]: ...


class YFinanceMarketData:
    def get_latest_price(self, symbol: str) -> float:
        hist = yf.Ticker(symbol).history(period='2d', interval='1d')
        if hist.empty:
            raise ValueError(f'no price history for {symbol}')
        return float(hist['Close'].dropna().iloc[-1])

    def get_recent_closes(self, symbol: str, interval: str, lookback_bars: int) -> list[float]:
        period = '3mo' if interval.endswith('d') else '30d'
        hist = yf.Ticker(symbol).history(period=period, interval=interval)
        closes = [float(x) for x in hist['Close'].dropna().tolist()[-lookback_bars:]]
        return closes

    def get_recent_volumes(self, symbol: str, interval: str, lookback_bars: int) -> list[float]:
        period = '3mo' if interval.endswith('d') else '30d'
        hist = yf.Ticker(symbol).history(period=period, interval=interval)
        volumes = [float(x) for x in hist['Volume'].fillna(0.0).tolist()[-lookback_bars:]]
        return volumes


class PollingMarketDataStream:
    def __init__(self, provider: MarketDataProvider | None = None, source: str = 'polling'):
        self.provider = provider or YFinanceMarketData()
        self.source = source
        self._sequence = 0

    def next_events(self, symbols: list[str]) -> list[MarketEvent]:
        emitted_at = datetime.now(timezone.utc).isoformat()
        events: list[MarketEvent] = []
        for symbol in symbols:
            self._sequence += 1
            events.append(
                MarketEvent(
                    symbol=symbol,
                    price=float(self.provider.get_latest_price(symbol)),
                    event_time=emitted_at,
                    event_type='price_tick',
                    source=self.source,
                    sequence=self._sequence,
                )
            )
        return events


def capture_account_snapshot(db: TradingDB, cash_usd: float = 10000.0) -> int:
    position_totals = db.fetchone(
        'SELECT COALESCE(SUM(ABS(market_value)),0) AS gross, COALESCE(SUM(market_value),0) AS net, COUNT(*) AS positions FROM positions'
    )
    gross = float(position_totals['gross']) if position_totals else 0.0
    net = float(position_totals['net']) if position_totals else 0.0
    positions = int(position_totals['positions']) if position_totals else 0

    fill_totals = db.fetchone(
        """
        SELECT COALESCE(SUM(
            CASE
                WHEN side='sell' THEN (price * quantity) - fee
                ELSE -((price * quantity) + fee)
            END
        ), 0) AS cash_delta
        FROM fills
        """
    )
    current_cash = float(cash_usd) + (float(fill_totals['cash_delta']) if fill_totals else 0.0)
    equity = current_cash + net

    peak_row = db.fetchone('SELECT MAX(equity_usd) AS peak_equity FROM account_snapshots')
    peak_equity = max(float(peak_row['peak_equity'] or 0.0), equity) if peak_row else equity
    drawdown_pct = ((peak_equity - equity) / peak_equity * 100.0) if peak_equity > 0 else 0.0

    raw = {
        'positions': positions,
        'gross_exposure_usd': gross,
        'net_exposure_usd': net,
        'peak_equity_usd': peak_equity,
    }
    cur = db.execute(
        'INSERT INTO account_snapshots(captured_at, cash_usd, equity_usd, gross_exposure_usd, net_exposure_usd, drawdown_pct, raw_json) VALUES(?,?,?,?,?,?,?)',
        (datetime.now(timezone.utc).isoformat(), current_cash, equity, gross, net, drawdown_pct, json.dumps(raw)),
    )
    return int(cur.lastrowid)


def refresh_position_market_values(db: TradingDB, cfg: TradingConfig, provider: MarketDataProvider | None = None) -> None:
    provider = provider or YFinanceMarketData()
    for row in db.fetchall('SELECT symbol, quantity, avg_cost FROM positions'):
        price = provider.get_latest_price(row['symbol'])
        qty = float(row['quantity'])
        market_value = qty * price
        unrealized = (price - float(row['avg_cost'])) * qty
        db.execute('UPDATE positions SET market_price=?, market_value=?, unrealized_pnl=?, updated_at=? WHERE symbol=?',
                   (price, market_value, unrealized, datetime.now(timezone.utc).isoformat(), row['symbol']))
