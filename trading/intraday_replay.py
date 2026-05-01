from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from statistics import mean, pstdev
from typing import Any

import yfinance as yf

from trading.config import TradingConfig, load_trading_config
from trading.db import init_db
from trading.models import MarketEvent
from trading.strategies.intraday_breakout_v1 import IntradayBreakoutV1Strategy


@dataclass
class HistoricalBar:
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class ExecutionAssumptions:
    scenario_name: str = 'baseline'
    base_slippage_bps: float = 10.0
    fee_bps: float = 5.0
    asset_penalty_bps: dict[str, float] = field(default_factory=dict)
    session_penalty_bps: dict[str, float] = field(default_factory=lambda: {'off_hours': 5.0})
    stress_multiplier: float = 1.0

    def total_cost_bps(self, symbol: str, timestamp: str) -> float:
        session = _session_label(timestamp)
        raw = self.base_slippage_bps + self.fee_bps
        raw += float(self.asset_penalty_bps.get(symbol, 0.0))
        raw += float(self.session_penalty_bps.get(session, 0.0))
        return raw * self.stress_multiplier


class HistoricalBarMarketData:
    def __init__(self, bars_by_symbol: dict[str, list[HistoricalBar]], current_index_by_symbol: dict[str, int] | None = None):
        self.bars_by_symbol = bars_by_symbol
        self.current_index_by_symbol = current_index_by_symbol or {}

    def get_recent_closes(self, symbol: str, interval: str, lookback_bars: int) -> list[float]:
        bars = self.bars_by_symbol[symbol]
        idx = self.current_index_by_symbol.get(symbol, len(bars) - 1)
        prefix = bars[: idx + 1]
        return [float(bar.close) for bar in prefix[-lookback_bars:]]

    def get_latest_price(self, symbol: str) -> float:
        bars = self.bars_by_symbol[symbol]
        idx = self.current_index_by_symbol.get(symbol, len(bars) - 1)
        return float(bars[idx].close)


def default_execution_assumptions() -> dict[str, ExecutionAssumptions]:
    penalties = {'BTC-USD': 0.0, 'ETH-USD': 2.0, 'SOL-USD': 5.0}
    return {
        'baseline': ExecutionAssumptions(
            scenario_name='baseline',
            base_slippage_bps=10.0,
            fee_bps=5.0,
            asset_penalty_bps=penalties,
            session_penalty_bps={'off_hours': 5.0},
            stress_multiplier=1.0,
        ),
        'adverse': ExecutionAssumptions(
            scenario_name='adverse',
            base_slippage_bps=13.0,
            fee_bps=5.0,
            asset_penalty_bps=penalties,
            session_penalty_bps={'europe': 2.0, 'off_hours': 8.0},
            stress_multiplier=1.15,
        ),
        'stress': ExecutionAssumptions(
            scenario_name='stress',
            base_slippage_bps=16.0,
            fee_bps=5.0,
            asset_penalty_bps=penalties,
            session_penalty_bps={'asia': 4.0, 'europe': 3.0, 'off_hours': 10.0},
            stress_multiplier=1.3,
        ),
    }


def load_intraday_bars(symbol: str, interval: str = '1h', period: str = '60d') -> list[HistoricalBar]:
    hist = yf.Ticker(symbol).history(period=period, interval=interval)
    bars: list[HistoricalBar] = []
    for ts, row in hist.iterrows():
        bars.append(
            HistoricalBar(
                timestamp=ts.isoformat(),
                open=float(row['Open']),
                high=float(row['High']),
                low=float(row['Low']),
                close=float(row['Close']),
                volume=float(row.get('Volume', 0.0) or 0.0),
            )
        )
    return bars


def apply_execution_price(price: float, side: str, slippage_bps: float = 10.0, fee_bps: float = 5.0) -> float:
    multiplier = 1 + (slippage_bps + fee_bps) / 10000.0
    return price * multiplier if side.lower() == 'buy' else price / multiplier


def execution_price_from_assumptions(price: float, side: str, symbol: str, timestamp: str, assumptions: ExecutionAssumptions | None = None) -> float:
    active = assumptions or default_execution_assumptions()['baseline']
    total_cost_bps = active.total_cost_bps(symbol, timestamp)
    slippage_bps = max(0.0, total_cost_bps - active.fee_bps)
    return apply_execution_price(price, side, slippage_bps=slippage_bps, fee_bps=active.fee_bps)


def _session_label(timestamp: str) -> str:
    hour = datetime.fromisoformat(timestamp).hour
    if 1 <= hour < 8:
        return 'asia'
    if 8 <= hour < 13:
        return 'europe'
    if 13 <= hour < 20:
        return 'us_overlap'
    return 'off_hours'


def _window_slices(total: int, window_size: int, step: int) -> list[tuple[int, int, str]]:
    ranges = []
    start = 0
    idx = 1
    while start + window_size <= total:
        end = start + window_size
        ranges.append((start, end, f'window-{idx:02d}'))
        start += step
        idx += 1
    if not ranges and total > 0:
        ranges.append((0, total, 'window-01'))
    return ranges


def _range_pct(high: float, low: float) -> float:
    return ((high - low) / low) * 100 if low else 0.0


def _classify_regime(bars: list[HistoricalBar]) -> dict[str, Any]:
    if len(bars) < 2:
        return {'label': 'unknown', 'drift_pct': 0.0, 'realized_volatility_pct': 0.0, 'range_pct': 0.0, 'shock_pct': 0.0}
    closes = [float(bar.close) for bar in bars]
    returns = [((closes[i] / closes[i - 1]) - 1) * 100 for i in range(1, len(closes)) if closes[i - 1]]
    drift_pct = ((closes[-1] / closes[0]) - 1) * 100 if closes[0] else 0.0
    realized_volatility_pct = pstdev(returns) if len(returns) > 1 else abs(returns[0]) if returns else 0.0
    range_pct = _range_pct(max(bar.high for bar in bars), min(bar.low for bar in bars))
    shock_pct = max((abs(r) for r in returns), default=0.0)
    label = 'chop'
    if shock_pct >= 2.5:
        label = 'event_shock'
    elif realized_volatility_pct >= 1.25:
        label = 'high_vol'
    elif abs(drift_pct) >= 2.0 and realized_volatility_pct <= 1.2:
        label = 'trend'
    elif realized_volatility_pct <= 0.3 and range_pct <= 2.5:
        label = 'low_vol'
    return {
        'label': label,
        'drift_pct': round(drift_pct, 6),
        'realized_volatility_pct': round(realized_volatility_pct, 6),
        'range_pct': round(range_pct, 6),
        'shock_pct': round(shock_pct, 6),
    }


def _longest_losing_streak(trades: list[dict[str, Any]]) -> int:
    longest = 0
    current = 0
    for trade in trades:
        if trade['gross_return_pct'] < 0:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _summarize_trade_downside(trades: list[dict[str, Any]]) -> dict[str, Any]:
    worst_trade = min((t['gross_return_pct'] for t in trades), default=0.0)
    return {
        'trade_count': len(trades),
        'worst_trade_return_pct': round(worst_trade, 6),
        'longest_losing_streak': _longest_losing_streak(trades),
    }


def _readiness_blockers(packet: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    if packet['trade_frequency']['total_trades'] < 40:
        blockers.append('insufficient_trade_count')
    if packet['drawdown']['max_drawdown_pct'] > 5.0:
        blockers.append('drawdown_too_high')
    if packet['concentration']['dominant_session_share'] > 0.85:
        blockers.append('session_concentration_too_high')
    if packet['robustness']['positive_sensitivity_ratio'] < 0.5:
        blockers.append('parameter_sensitivity_too_fragile')
    live_vs_shadow = packet.get('live_vs_shadow') or {}
    if live_vs_shadow.get('status') == 'diverged':
        blockers.append('live_vs_shadow_diverged')
    return blockers


def summarize_live_vs_shadow(shadow_rows: list[dict[str, Any]], live_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if not live_rows:
        return {'status': 'not_available'}
    expected_trade_count = sum(row.get('trade_count', 0) for row in shadow_rows)
    realized_trade_count = sum(row.get('trade_count', 0) for row in live_rows)
    expected_avg_return = mean(row.get('total_return_pct', 0.0) for row in shadow_rows) if shadow_rows else 0.0
    realized_avg_return = mean(row.get('total_return_pct', 0.0) for row in live_rows) if live_rows else 0.0
    trade_ratio = (realized_trade_count / expected_trade_count) if expected_trade_count else 0.0
    return_delta = realized_avg_return - expected_avg_return
    status = 'aligned'
    if expected_trade_count and (trade_ratio < 0.5 or trade_ratio > 1.5 or return_delta < -0.5):
        status = 'diverged'
    return {
        'status': status,
        'expected_trade_count': expected_trade_count,
        'realized_trade_count': realized_trade_count,
        'trade_ratio': round(trade_ratio, 6),
        'expected_avg_return_pct': round(expected_avg_return, 6),
        'realized_avg_return_pct': round(realized_avg_return, 6),
        'avg_return_delta_pct': round(return_delta, 6),
    }


def run_intraday_breakout_replay(
    cfg: TradingConfig,
    symbol: str,
    bars: list[HistoricalBar],
    window_name: str,
    slippage_bps: float = 10.0,
    fee_bps: float = 5.0,
    stop_loss_pct: float = 1.5,
    take_profit_pct: float = 3.0,
    max_holding_bars: int = 8,
    starting_cash_usd: float = 10000.0,
    execution_assumptions: ExecutionAssumptions | None = None,
) -> dict[str, Any]:
    provider = HistoricalBarMarketData({symbol: bars})
    strategy = IntradayBreakoutV1Strategy(market_data=provider)
    db = init_db(':memory:')
    cash = starting_cash_usd
    equity_curve: list[float] = []
    trades: list[dict[str, Any]] = []
    open_trade: dict[str, Any] | None = None
    try:
        for idx, bar in enumerate(bars):
            provider.current_index_by_symbol[symbol] = idx
            event = MarketEvent(symbol=symbol, price=bar.close, event_time=bar.timestamp, sequence=idx + 1)
            if open_trade is not None:
                held_bars = idx - open_trade['entry_index']
                pnl_pct = ((bar.close / open_trade['entry_price']) - 1) * 100 if open_trade['entry_price'] else 0.0
                should_exit = pnl_pct <= -stop_loss_pct or pnl_pct >= take_profit_pct or held_bars >= max_holding_bars
                if should_exit:
                    if execution_assumptions is not None:
                        exit_price = execution_price_from_assumptions(bar.close, 'sell', symbol, bar.timestamp, execution_assumptions)
                    else:
                        exit_price = apply_execution_price(bar.close, 'sell', slippage_bps=slippage_bps, fee_bps=fee_bps)
                    gross_return_pct = ((exit_price / open_trade['entry_price']) - 1) * 100 if open_trade['entry_price'] else 0.0
                    cash += open_trade['size_notional_usd'] * (gross_return_pct / 100.0)
                    trade = dict(open_trade)
                    trade.update({
                        'exit_timestamp': bar.timestamp,
                        'exit_price': exit_price,
                        'gross_return_pct': round(gross_return_pct, 6),
                        'holding_bars': held_bars,
                        'exit_reason': 'take_profit' if pnl_pct >= take_profit_pct else 'stop_loss' if pnl_pct <= -stop_loss_pct else 'time_stop',
                    })
                    trades.append(trade)
                    db.execute('DELETE FROM positions WHERE symbol=?', (symbol,))
                    open_trade = None
            signals, intents = strategy.on_market_event(cfg, db, event)
            if open_trade is None and intents:
                intent = intents[0]
                if execution_assumptions is not None:
                    entry_price = execution_price_from_assumptions(bar.close, 'buy', symbol, bar.timestamp, execution_assumptions)
                else:
                    entry_price = apply_execution_price(bar.close, 'buy', slippage_bps=slippage_bps, fee_bps=fee_bps)
                open_trade = {
                    'symbol': symbol,
                    'entry_timestamp': bar.timestamp,
                    'entry_price': entry_price,
                    'entry_index': idx,
                    'size_notional_usd': float(intent.size_notional_usd or cfg.intraday_engine.position_size_notional_usd),
                    'session': _session_label(bar.timestamp),
                    'execution_scenario': execution_assumptions.scenario_name if execution_assumptions is not None else 'legacy_manual',
                }
                qty = open_trade['size_notional_usd'] / entry_price if entry_price else 0.0
                db.execute(
                    'INSERT INTO positions(symbol, quantity, avg_cost, market_price, market_value, unrealized_pnl, opened_at, updated_at) VALUES(?,?,?,?,?,?,?,?)',
                    (symbol, qty, entry_price, entry_price, qty * entry_price, 0.0, bar.timestamp, bar.timestamp),
                )
            mark_equity = cash
            if open_trade is not None:
                qty = open_trade['size_notional_usd'] / open_trade['entry_price'] if open_trade['entry_price'] else 0.0
                mark_equity += qty * bar.close - open_trade['size_notional_usd']
            equity_curve.append(mark_equity)
        if open_trade is not None:
            final_bar = bars[-1]
            if execution_assumptions is not None:
                exit_price = execution_price_from_assumptions(final_bar.close, 'sell', symbol, final_bar.timestamp, execution_assumptions)
            else:
                exit_price = apply_execution_price(final_bar.close, 'sell', slippage_bps=slippage_bps, fee_bps=fee_bps)
            gross_return_pct = ((exit_price / open_trade['entry_price']) - 1) * 100 if open_trade['entry_price'] else 0.0
            cash += open_trade['size_notional_usd'] * (gross_return_pct / 100.0)
            trade = dict(open_trade)
            trade.update({
                'exit_timestamp': final_bar.timestamp,
                'exit_price': exit_price,
                'gross_return_pct': round(gross_return_pct, 6),
                'holding_bars': len(bars) - 1 - open_trade['entry_index'],
                'exit_reason': 'window_end',
            })
            trades.append(trade)
            if equity_curve:
                equity_curve[-1] = cash
        peak = starting_cash_usd
        max_drawdown_pct = 0.0
        for equity in equity_curve:
            peak = max(peak, equity)
            if peak > 0:
                dd = ((peak - equity) / peak) * 100
                max_drawdown_pct = max(max_drawdown_pct, dd)
        total_return_pct = ((cash / starting_cash_usd) - 1) * 100 if starting_cash_usd else 0.0
        session_stats: dict[str, dict[str, Any]] = {}
        for trade in trades:
            bucket = session_stats.setdefault(trade['session'], {'trade_count': 0, 'avg_return_pct': 0.0})
            bucket['trade_count'] += 1
            bucket['avg_return_pct'] += trade['gross_return_pct']
        for bucket in session_stats.values():
            if bucket['trade_count']:
                bucket['avg_return_pct'] = round(bucket['avg_return_pct'] / bucket['trade_count'], 6)
        regime = _classify_regime(bars)
        downside = _summarize_trade_downside(trades)
        dominant_session_share = max((stats['trade_count'] for stats in session_stats.values()), default=0) / len(trades) if trades else 0.0
        return {
            'symbol': symbol,
            'window_name': window_name,
            'trade_count': len(trades),
            'total_return_pct': round(total_return_pct, 6),
            'max_drawdown_pct': round(max_drawdown_pct, 6),
            'avg_trade_return_pct': round(mean([t['gross_return_pct'] for t in trades]), 6) if trades else 0.0,
            'win_rate_pct': round((sum(1 for t in trades if t['gross_return_pct'] > 0) / len(trades)) * 100, 6) if trades else 0.0,
            'session_stats': session_stats,
            'regime': regime,
            'downside': downside,
            'concentration': {'dominant_session_share': round(dominant_session_share, 6)},
            'execution_assumptions': {
                'scenario_name': execution_assumptions.scenario_name if execution_assumptions is not None else 'legacy_manual',
                'base_slippage_bps': execution_assumptions.base_slippage_bps if execution_assumptions is not None else slippage_bps,
                'fee_bps': execution_assumptions.fee_bps if execution_assumptions is not None else fee_bps,
            },
            'trades': trades,
        }
    finally:
        db.close()


def run_multi_window_evaluation(
    cfg: TradingConfig,
    symbols: list[str],
    bars_by_symbol: dict[str, list[HistoricalBar]],
    window_size: int = 240,
    step: int = 120,
    slippage_bps: float = 10.0,
    fee_bps: float = 5.0,
    stop_loss_pct: float = 1.5,
    take_profit_pct: float = 3.0,
    max_holding_bars: int = 8,
    execution_assumptions: ExecutionAssumptions | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for symbol in symbols:
        bars = bars_by_symbol[symbol]
        for start, end, window_name in _window_slices(len(bars), window_size, step):
            rows.append(
                run_intraday_breakout_replay(
                    cfg,
                    symbol,
                    bars[start:end],
                    window_name=window_name,
                    slippage_bps=slippage_bps,
                    fee_bps=fee_bps,
                    stop_loss_pct=stop_loss_pct,
                    take_profit_pct=take_profit_pct,
                    max_holding_bars=max_holding_bars,
                    execution_assumptions=execution_assumptions,
                )
            )
    return rows


def evaluate_parameter_sensitivity(
    cfg: TradingConfig,
    symbols: list[str],
    bars_by_symbol: dict[str, list[HistoricalBar]],
    compression_values: list[float],
    buffer_values: list[float],
    stop_values: list[float] | None = None,
    take_values: list[float] | None = None,
    hold_values: list[int] | None = None,
    execution_assumptions: ExecutionAssumptions | None = None,
) -> list[dict[str, Any]]:
    rows = []
    stop_values = stop_values or [1.5]
    take_values = take_values or [3.0]
    hold_values = hold_values or [8]
    for compression in compression_values:
        for buffer in buffer_values:
            for stop_loss_pct in stop_values:
                for take_profit_pct in take_values:
                    for max_holding_bars in hold_values:
                        cfg.intraday_engine.compression_threshold_pct = compression
                        cfg.intraday_engine.breakout_buffer_pct = buffer
                        replay_rows = run_multi_window_evaluation(
                            cfg,
                            symbols,
                            bars_by_symbol,
                            stop_loss_pct=stop_loss_pct,
                            take_profit_pct=take_profit_pct,
                            max_holding_bars=max_holding_bars,
                            execution_assumptions=execution_assumptions,
                        )
                        avg_net = mean([row['total_return_pct'] for row in replay_rows]) if replay_rows else 0.0
                        avg_dd = mean([row['max_drawdown_pct'] for row in replay_rows]) if replay_rows else 0.0
                        trade_count = sum(row['trade_count'] for row in replay_rows)
                        positive_ratio = sum(1 for row in replay_rows if row['total_return_pct'] > 0) / len(replay_rows) if replay_rows else 0.0
                        rows.append({
                            'compression_threshold_pct': compression,
                            'breakout_buffer_pct': buffer,
                            'stop_loss_pct': stop_loss_pct,
                            'take_profit_pct': take_profit_pct,
                            'max_holding_bars': max_holding_bars,
                            'avg_net_return_pct': round(avg_net, 6),
                            'avg_drawdown_pct': round(avg_dd, 6),
                            'trade_count': trade_count,
                            'positive_window_ratio': round(positive_ratio, 6),
                        })
    return rows


def build_promotion_packet(
    results: list[dict[str, Any]],
    sensitivity_rows: list[dict[str, Any]],
    strategy_name: str,
    live_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    per_asset: dict[str, dict[str, Any]] = {}
    per_session: dict[str, dict[str, Any]] = {}
    per_regime: dict[str, dict[str, Any]] = {}
    for row in results:
        asset_bucket = per_asset.setdefault(row['symbol'], {'windows': 0, 'trade_count': 0, 'avg_return_pct': 0.0, 'avg_drawdown_pct': 0.0})
        asset_bucket['windows'] += 1
        asset_bucket['trade_count'] += row['trade_count']
        asset_bucket['avg_return_pct'] += row['total_return_pct']
        asset_bucket['avg_drawdown_pct'] += row['max_drawdown_pct']
        regime_label = row.get('regime', {}).get('label', 'unknown')
        regime_bucket = per_regime.setdefault(regime_label, {'windows': 0, 'trade_count': 0, 'avg_return_pct': 0.0})
        regime_bucket['windows'] += 1
        regime_bucket['trade_count'] += row['trade_count']
        regime_bucket['avg_return_pct'] += row['total_return_pct']
        for session, stats in row.get('session_stats', {}).items():
            session_bucket = per_session.setdefault(session, {'trade_count': 0, 'avg_return_pct': 0.0})
            session_bucket['trade_count'] += stats['trade_count']
            session_bucket['avg_return_pct'] += stats['avg_return_pct'] * stats['trade_count']
    for bucket in per_asset.values():
        bucket['avg_return_pct'] = round(bucket['avg_return_pct'] / bucket['windows'], 6) if bucket['windows'] else 0.0
        bucket['avg_drawdown_pct'] = round(bucket['avg_drawdown_pct'] / bucket['windows'], 6) if bucket['windows'] else 0.0
    for session, bucket in per_session.items():
        bucket['avg_return_pct'] = round(bucket['avg_return_pct'] / bucket['trade_count'], 6) if bucket['trade_count'] else 0.0
    for bucket in per_regime.values():
        bucket['avg_return_pct'] = round(bucket['avg_return_pct'] / bucket['windows'], 6) if bucket['windows'] else 0.0
    total_trades = sum(r['trade_count'] for r in results)
    positive_sensitivity_ratio = sum(1 for row in sensitivity_rows if row.get('avg_net_return_pct', 0.0) > 0) / len(sensitivity_rows) if sensitivity_rows else 0.0
    dominant_session_share = max((bucket['trade_count'] for bucket in per_session.values()), default=0) / total_trades if total_trades else 0.0
    packet = {
        'strategy_name': strategy_name,
        'trade_frequency': {
            'total_windows': len(results),
            'total_trades': total_trades,
            'avg_trades_per_window': round(mean([r['trade_count'] for r in results]), 6) if results else 0.0,
        },
        'drawdown': {
            'max_drawdown_pct': round(max((r['max_drawdown_pct'] for r in results), default=0.0), 6),
            'avg_drawdown_pct': round(mean([r['max_drawdown_pct'] for r in results]), 6) if results else 0.0,
            'worst_window_return_pct': round(min((r['total_return_pct'] for r in results), default=0.0), 6),
        },
        'downside': {
            'worst_trade_return_pct': round(min((r.get('downside', {}).get('worst_trade_return_pct', 0.0) for r in results), default=0.0), 6),
            'longest_losing_streak': max((r.get('downside', {}).get('longest_losing_streak', 0) for r in results), default=0),
        },
        'concentration': {
            'dominant_session_share': round(dominant_session_share, 6),
            'dominant_regime': max(per_regime.items(), key=lambda item: item[1]['trade_count'])[0] if per_regime else 'unknown',
        },
        'robustness': {
            'positive_sensitivity_ratio': round(positive_sensitivity_ratio, 6),
            'sensitivity_case_count': len(sensitivity_rows),
            'avg_window_return_pct': round(mean([r['total_return_pct'] for r in results]), 6) if results else 0.0,
        },
        'per_asset_stats': per_asset,
        'per_session_stats': per_session,
        'per_regime_stats': per_regime,
        'sensitivity': sensitivity_rows,
        'live_vs_shadow': summarize_live_vs_shadow(results, live_rows),
        'windows': results,
    }
    packet['readiness'] = {
        'blockers': _readiness_blockers(packet),
        'meaningful_capital_ready': False,
    }
    return packet


def generate_promotion_packet(
    config_path: str,
    symbols: list[str],
    json_out: str,
    interval: str = '1h',
    period: str = '60d',
    scenario_name: str = 'baseline',
) -> dict[str, Any]:
    cfg = load_trading_config(config_path)
    bars_by_symbol = {symbol: load_intraday_bars(symbol, interval=interval, period=period) for symbol in symbols}
    assumptions = default_execution_assumptions().get(scenario_name, default_execution_assumptions()['baseline'])
    results = run_multi_window_evaluation(cfg, symbols, bars_by_symbol, execution_assumptions=assumptions)
    sensitivity = evaluate_parameter_sensitivity(
        cfg,
        symbols,
        bars_by_symbol,
        compression_values=[2.0, 2.5, 3.0],
        buffer_values=[0.1, 0.2, 0.3],
        execution_assumptions=assumptions,
    )
    packet = build_promotion_packet(results, sensitivity, strategy_name=cfg.intraday_engine.strategy_name)
    with open(json_out, 'w', encoding='utf-8') as fh:
        json.dump(packet, fh, indent=2)
    return packet
