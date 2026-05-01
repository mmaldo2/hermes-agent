from __future__ import annotations

import json
from pathlib import Path
import re
from statistics import mean, pstdev
from typing import Any

from trading.config import load_trading_config
from trading.upstream_research_windowing import apply_bar_fraction_window
from trading.intraday_replay import (
    ExecutionAssumptions,
    HistoricalBar,
    _classify_regime,
    _range_pct,
    _session_label,
    _window_slices,
    apply_execution_price,
    default_execution_assumptions,
)


DEFAULT_PROMOTION_PACKET_ROOT = Path.home() / '.hermes' / 'logs' / 'fast-desk-promotion-packets'


def _slug_token(value: Any) -> str:
    if isinstance(value, float):
        raw = f'{value:g}'
    else:
        raw = str(value)
    token = raw.replace('.', 'p').replace('-', 'm').replace(':', '-').replace(' ', '-')
    token = re.sub(r'[^a-zA-Z0-9_-]+', '-', token)
    return token.strip('-').lower()


def build_candidate_id(candidate: dict[str, Any]) -> str:
    explicit = str(candidate.get('candidate_id') or '').strip()
    if explicit:
        token = re.sub(r'[^a-zA-Z0-9_-]+', '-', explicit)
        return token.strip('-').lower()
    parts = [
        str(candidate['family']),
        str(candidate.get('session_window_name') or f"{candidate['session_start_hour_utc']}-{candidate['session_end_hour_utc']}"),
        f"comp{_slug_token(candidate['compression_threshold_pct'])}",
        f"buf{_slug_token(candidate['breakout_buffer_pct'])}",
        f"sl{_slug_token(candidate['stop_loss_pct'])}",
        f"tp{_slug_token(candidate['take_profit_pct'])}",
        f"hold{_slug_token(candidate['max_holding_bars'])}",
        f"size{_slug_token(candidate['position_size_notional_usd'])}",
        f"break{_slug_token(candidate['breakout_lookback_bars'])}",
        f"compr{_slug_token(candidate['compression_lookback_bars'])}",
        f"trend{_slug_token(candidate['trend_lookback_bars'])}",
    ]
    if 'activity_ratio_threshold' in candidate and candidate['family'] in {'breakout_activity', 'breakout_retest_activity', 'breakout_leadership_activity', 'breakout_peer_confirmation'}:
        parts.append(f"act{_slug_token(candidate['activity_ratio_threshold'])}")
    if candidate['family'] == 'breakout_retest_activity':
        parts.append(f"ret{_slug_token(candidate.get('retest_tolerance_pct', 0.2))}")
    if candidate['family'] == 'breakout_peer_confirmation':
        parts.append(f"peer{_slug_token(candidate.get('peer_confirmation_min_count', 1))}")
        parts.append(f"tol{_slug_token(candidate.get('peer_breakout_tolerance_pct', 0.25))}")
    return '-'.join(_slug_token(part) for part in parts if str(part).strip())


def _aggregate_rows(rows: list[dict[str, Any]], expected_symbols: list[str] | None = None) -> dict[str, Any]:
    symbols = sorted(expected_symbols or {row['symbol'] for row in rows})
    asset_avgs: dict[str, float] = {}
    asset_trade_counts: dict[str, int] = {}
    regime_counts: dict[str, int] = {}
    session_trade_counts: dict[str, int] = {}
    for symbol in symbols:
        subset = [row for row in rows if row['symbol'] == symbol]
        asset_avgs[symbol] = round(mean(row['total_return_pct'] for row in subset), 6) if subset else 0.0
        asset_trade_counts[symbol] = sum(row['trade_count'] for row in subset)
    for row in rows:
        regime_label = row.get('regime', {}).get('label', 'unknown')
        regime_counts[regime_label] = regime_counts.get(regime_label, 0) + row['trade_count']
        for session, stats in row.get('session_stats', {}).items():
            session_trade_counts[session] = session_trade_counts.get(session, 0) + int(stats.get('trade_count', 0))
    total_trades = sum(row['trade_count'] for row in rows)
    dominant_regime_share = max(regime_counts.values(), default=0) / total_trades if total_trades else 0.0
    aggregate_session_concentration = max(session_trade_counts.values(), default=0) / total_trades if total_trades else 0.0
    avg_net = mean(row['total_return_pct'] for row in rows) if rows else 0.0
    max_dd = max((row['max_drawdown_pct'] for row in rows), default=0.0)
    worst_window_return = min((row['total_return_pct'] for row in rows), default=0.0)
    positive_windows = sum(1 for row in rows if row['total_return_pct'] > 0)
    dispersion = pstdev(list(asset_avgs.values())) if len(asset_avgs) > 1 else 0.0
    longest_losing_streak = max((row.get('downside', {}).get('longest_losing_streak', 0) for row in rows), default=0)
    avg_trade_return_pct = mean([row.get('avg_trade_return_pct', 0.0) for row in rows]) if rows else 0.0
    return {
        'avg_net_return_pct': round(avg_net, 6),
        'max_drawdown_pct': round(max_dd, 6),
        'worst_window_return_pct': round(worst_window_return, 6),
        'total_trades': total_trades,
        'positive_windows': positive_windows,
        'per_asset_avg_return_pct': asset_avgs,
        'per_asset_trade_count': asset_trade_counts,
        'dispersion': round(dispersion, 6),
        'dominant_regime_share': round(dominant_regime_share, 6),
        'regime_counts': regime_counts,
        'session_trade_counts': session_trade_counts,
        'session_concentration': round(aggregate_session_concentration, 6),
        'longest_losing_streak': longest_losing_streak,
        'avg_trade_return_pct': round(avg_trade_return_pct, 6),
    }


def identify_readiness_blockers(candidate_summary: dict[str, Any]) -> list[str]:
    baseline = candidate_summary['baseline_summary']
    stress = candidate_summary['stress_summary']
    blockers: list[str] = []
    if baseline['avg_net_return_pct'] <= 0:
        blockers.append('baseline_non_positive')
    if stress['avg_net_return_pct'] <= 0:
        blockers.append('stress_non_positive')
    if baseline['max_drawdown_pct'] >= 5.0:
        blockers.append('drawdown_too_high')
    if baseline['worst_window_return_pct'] <= -1.5:
        blockers.append('worst_window_too_negative')
    if baseline['per_asset_avg_return_pct'] and min(baseline['per_asset_avg_return_pct'].values()) <= 0:
        blockers.append('negative_asset_average')
    if baseline['per_asset_trade_count'] and min(baseline['per_asset_trade_count'].values()) < 10:
        blockers.append('insufficient_asset_trade_count')
    if baseline['dispersion'] >= 0.01:
        blockers.append('cross_asset_dispersion_too_high')
    if baseline['dominant_regime_share'] >= 0.8:
        blockers.append('regime_concentration_too_high')
    if baseline['session_concentration'] >= 0.95:
        blockers.append('session_concentration_too_high')
    if baseline['longest_losing_streak'] > 4:
        blockers.append('losing_streak_too_long')
    return blockers


def _candidate_parameters(candidate_summary: dict[str, Any]) -> dict[str, Any]:
    keys = [
        'candidate_id', 'family', 'session_window_name', 'session_start_hour_utc', 'session_end_hour_utc',
        'compression_threshold_pct', 'breakout_buffer_pct', 'stop_loss_pct', 'take_profit_pct',
        'max_holding_bars', 'position_size_notional_usd', 'bar_interval', 'lookback_bars', 'breakout_lookback_bars',
        'compression_lookback_bars', 'trend_lookback_bars', 'activity_ratio_threshold', 'exit_on_trend_break',
        'retest_tolerance_pct', 'peer_confirmation_min_count', 'peer_breakout_tolerance_pct',
        'bar_window_start_fraction', 'bar_window_end_fraction', 'research_window_stage',
    ]
    return {key: candidate_summary[key] for key in keys if key in candidate_summary}


def build_candidate_packet(candidate_summary: dict[str, Any]) -> dict[str, Any]:
    baseline = candidate_summary['baseline_summary']
    stress = candidate_summary['stress_summary']
    readiness_blockers = list(candidate_summary['readiness_blockers'])
    packet_role = 'review_only_blocked_candidate' if readiness_blockers else 'review_only_requires_upstream_validation'
    return {
        'candidate_id': candidate_summary['candidate_id'],
        'family': candidate_summary['family'],
        'packet_role': packet_role,
        'promotion_boundary': 'legacy_autoresearch_packet_requires_discovery_holdout_plateau',
        'shadow_admissible': False,
        'frozen_parameters': _candidate_parameters(candidate_summary),
        'baseline_summary': baseline,
        'stress_summary': stress,
        'trade_frequency_summary': {
            'total_trades': baseline['total_trades'],
            'per_asset_trade_count': baseline['per_asset_trade_count'],
            'session_trade_counts': baseline['session_trade_counts'],
        },
        'downside_summary': {
            'baseline_max_drawdown_pct': baseline['max_drawdown_pct'],
            'baseline_worst_window_return_pct': baseline['worst_window_return_pct'],
            'baseline_longest_losing_streak': baseline['longest_losing_streak'],
            'stress_max_drawdown_pct': stress['max_drawdown_pct'],
            'stress_worst_window_return_pct': stress['worst_window_return_pct'],
        },
        'concentration_summary': {
            'dispersion': baseline['dispersion'],
            'dominant_regime_share': baseline['dominant_regime_share'],
            'session_concentration': baseline['session_concentration'],
        },
        'regime_summary': {
            'baseline_regime_counts': baseline['regime_counts'],
            'stress_regime_counts': stress['regime_counts'],
        },
        'readiness_blockers': readiness_blockers,
        'operator_safe_summary_line': candidate_summary['operator_safe_summary_line'],
    }


def _embedded_theory_normalized(value: Any) -> str:
    return re.sub(r'[^a-z0-9]+', '', str(value).lower())


_EMBEDDED_THEORY_BLOCKED_TERMS = {
    'shadow',
    'entrypoint',
    'entry',
    'proposed',
    'promotion',
    'runtime',
    'runtimeconfigpath',
    'config',
    'path',
    'paper',
    'live',
    'callable',
    'module',
    'code',
}
_SAFE_EMBEDDED_THEORY_STATUSES = {'ready', 'no_source_candidates', 'no_actionable_theories'}


def _embedded_theory_text_is_safe(value: Any) -> bool:
    normalized = _embedded_theory_normalized(value)
    return bool(normalized) and not any(term in normalized for term in _EMBEDDED_THEORY_BLOCKED_TERMS)


def _safe_embedded_theory_counts(raw_counts: Any) -> dict[str, int | float]:
    if not isinstance(raw_counts, dict):
        return {}
    safe: dict[str, int | float] = {}
    for key, value in raw_counts.items():
        key_text = str(key).strip().lower()
        if not _embedded_theory_text_is_safe(key_text):
            continue
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        safe[key_text] = value
    return safe


def _sanitize_embedded_theory_slate(raw_slate: dict[str, Any]) -> dict[str, Any]:
    hypotheses = list(raw_slate.get('hypotheses') or [])
    hypothesis_ids = [
        str(hypothesis.get('hypothesis_id'))
        for hypothesis in hypotheses
        if _embedded_theory_text_is_safe(hypothesis.get('hypothesis_id'))
    ]
    raw_source_summary = raw_slate.get('source_summary') if isinstance(raw_slate.get('source_summary'), dict) else {}
    source_summary = {
        key: int(raw_source_summary.get(key) or 0)
        for key in ('top_candidate_count', 'survivor_count', 'packet_count')
        if key in raw_source_summary and isinstance(raw_source_summary.get(key), int)
    }
    raw_status = str(raw_slate.get('status') or 'unknown')
    status = raw_status if raw_status in _SAFE_EMBEDDED_THEORY_STATUSES else 'unknown'
    return {
        'packet_type': 'fast_desk_theory_slate',
        'status': status,
        'source_summary': source_summary,
        'blocker_counts': _safe_embedded_theory_counts(raw_slate.get('blocker_counts')),
        'hypothesis_count': len(hypotheses),
        'hypothesis_ids': hypothesis_ids,
        'execution_boundary': 'embedded_theory_summary_research_only_no_runtime_calls',
        'recommended_next_action': 'run_standalone_theory_engine_then_emit_v1_research_manifests',
    }


def write_candidate_packets(candidates: list[dict[str, Any]], packet_root: str | Path, limit: int = 10) -> list[str]:
    root = Path(packet_root)
    root.mkdir(parents=True, exist_ok=True)
    paths: list[str] = []
    for candidate_summary in candidates[:limit]:
        packet = build_candidate_packet(candidate_summary)
        packet_path = root / f"{candidate_summary['candidate_id']}.json"
        packet_path.write_text(json.dumps(packet, indent=2), encoding='utf-8')
        paths.append(str(packet_path))
    return paths


def _cost_bps(candidate: dict[str, Any], symbol: str, timestamp: str, assumptions: ExecutionAssumptions) -> float:
    base = assumptions.total_cost_bps(symbol, timestamp)
    candidate_penalty = float(candidate.get('extra_session_penalty_bps', {}).get(_session_label(timestamp), 0.0))
    return base + candidate_penalty


def _peer_confirmation_ok(
    candidate: dict[str, Any],
    symbol: str,
    idx: int,
    all_bars_by_symbol: dict[str, list[HistoricalBar]],
) -> bool:
    trend_lookback = int(candidate['trend_lookback_bars'])
    breakout_lookback = int(candidate['breakout_lookback_bars'])
    tolerance_pct = float(candidate.get('peer_breakout_tolerance_pct', 0.25))
    min_count = int(candidate.get('peer_confirmation_min_count', 1))
    confirmations = 0
    for peer_symbol, peer_bars in all_bars_by_symbol.items():
        if peer_symbol == symbol or idx >= len(peer_bars):
            continue
        peer_prior = peer_bars[:idx]
        if len(peer_prior) < max(trend_lookback, breakout_lookback) + 1:
            continue
        peer_trend_window = peer_prior[-trend_lookback:]
        peer_breakout_window = peer_prior[-breakout_lookback:]
        peer_price = peer_bars[idx].close
        peer_trend_avg = mean(bar.close for bar in peer_trend_window)
        peer_trend_ok = ((peer_price / peer_trend_avg) - 1) * 100 > 0 if peer_trend_avg else False
        peer_recent_high = max(bar.high for bar in peer_breakout_window)
        tolerance_level = peer_recent_high * (1 - tolerance_pct / 100.0)
        peer_near_breakout = peer_price >= tolerance_level if peer_recent_high else False
        if peer_trend_ok and peer_near_breakout:
            confirmations += 1
        if confirmations >= min_count:
            return True
    return False


def _simulate_candidate_on_window(
    candidate: dict[str, Any],
    symbol: str,
    bars: list[HistoricalBar],
    all_bars_by_symbol: dict[str, list[HistoricalBar]],
    assumptions: ExecutionAssumptions,
    starting_cash_usd: float = 10000.0,
) -> dict[str, Any]:
    family = candidate['family']
    compression = float(candidate['compression_threshold_pct'])
    buffer = float(candidate['breakout_buffer_pct'])
    stop_loss_pct = float(candidate['stop_loss_pct'])
    take_profit_pct = float(candidate['take_profit_pct'])
    hold_bars = int(candidate['max_holding_bars'])
    start_hour = int(candidate['session_start_hour_utc'])
    end_hour = int(candidate['session_end_hour_utc'])
    breakout_lookback = int(candidate['breakout_lookback_bars'])
    compression_lookback = int(candidate['compression_lookback_bars'])
    trend_lookback = int(candidate['trend_lookback_bars'])
    position_size = float(candidate['position_size_notional_usd'])
    activity_threshold = float(candidate.get('activity_ratio_threshold', 1.0))
    retest_tolerance_pct = float(candidate.get('retest_tolerance_pct', 0.25))

    cash = starting_cash_usd
    open_trade = None
    trades: list[dict[str, Any]] = []
    equities: list[float] = []
    reasons = {
        'session_block': 0,
        'compression_block': 0,
        'trend_block': 0,
        'breakout_block': 0,
        'activity_block': 0,
        'leadership_block': 0,
        'peer_block': 0,
        'retest_block': 0,
        'position_block': 0,
        'entered': 0,
    }
    start_index = max(breakout_lookback + 1, compression_lookback + 1, trend_lookback)
    for idx in range(start_index, len(bars)):
        bar = bars[idx]
        hour = int(bar.timestamp[11:13])
        in_session = (start_hour <= hour < end_hour) if start_hour < end_hour else (hour >= start_hour or hour < end_hour)
        price = bar.close
        exited_this_bar = False
        if open_trade is not None:
            held = idx - open_trade['entry_index']
            pnl_pct = ((price / open_trade['entry_price']) - 1) * 100 if open_trade['entry_price'] else 0.0
            trend_avg_for_exit = mean(b.close for b in bars[:idx][-trend_lookback:]) if bars[:idx][-trend_lookback:] else price
            trend_broken = price < trend_avg_for_exit
            should_exit_on_trend_break = bool(candidate.get('exit_on_trend_break', True))
            if pnl_pct <= -stop_loss_pct or pnl_pct >= take_profit_pct or held >= hold_bars or (should_exit_on_trend_break and trend_broken):
                sell_cost_bps = _cost_bps(candidate, symbol, bar.timestamp, assumptions)
                exit_price = apply_execution_price(price, 'sell', slippage_bps=sell_cost_bps - assumptions.fee_bps, fee_bps=assumptions.fee_bps)
                gross_return_pct = ((exit_price / open_trade['entry_price']) - 1) * 100 if open_trade['entry_price'] else 0.0
                cash += open_trade['size_notional_usd'] * (gross_return_pct / 100.0)
                trades.append({
                    **open_trade,
                    'exit_timestamp': bar.timestamp,
                    'exit_price': exit_price,
                    'gross_return_pct': round(gross_return_pct, 6),
                    'holding_bars': held,
                })
                open_trade = None
                exited_this_bar = True
        prior = bars[:idx]
        breakout_window = prior[-breakout_lookback:]
        compression_window = prior[-compression_lookback:]
        trend_window = prior[-trend_lookback:]
        recent_high = max(b.close for b in breakout_window)
        compression_low = min(b.close for b in compression_window)
        compression_pct = _range_pct(recent_high, compression_low)
        trend_avg = mean(b.close for b in trend_window)
        trend_pct = ((price / trend_avg) - 1) * 100 if trend_avg else 0.0
        activity_window = prior[-max(1, compression_lookback - 1):]
        activity_avg = mean(max(1.0, b.volume) for b in activity_window) if activity_window else 1.0
        activity_ratio = (bar.volume / activity_avg) if activity_avg else 1.0
        breakout_level = recent_high * (1 + buffer / 100.0)
        breakout_ok = price > breakout_level
        compression_ok = compression_pct <= compression
        trend_ok = trend_pct > 0
        if open_trade is not None:
            reasons['position_block'] += 1
        elif exited_this_bar:
            pass
        elif not in_session:
            reasons['session_block'] += 1
        elif not compression_ok:
            reasons['compression_block'] += 1
        elif not trend_ok:
            reasons['trend_block'] += 1
        elif not breakout_ok:
            reasons['breakout_block'] += 1
        else:
            family_ok = True
            if family in {'breakout_activity', 'breakout_retest_activity', 'breakout_leadership_activity', 'breakout_peer_confirmation'} and activity_ratio < activity_threshold:
                family_ok = False
                reasons['activity_block'] += 1
            if family in {'breakout_retest_activity'}:
                prev_close = prior[-1].close
                distance = abs((prev_close / recent_high) - 1) * 100 if recent_high else 999.0
                if distance > retest_tolerance_pct:
                    family_ok = False
                    reasons['retest_block'] += 1
            if family in {'breakout_leadership_activity'} and symbol != 'BTC-USD':
                if 'BTC-USD' not in all_bars_by_symbol:
                    family_ok = False
                    reasons['leadership_block'] += 1
                else:
                    btc_bars = all_bars_by_symbol['BTC-USD']
                    if idx >= len(btc_bars):
                        family_ok = False
                        reasons['leadership_block'] += 1
                    else:
                        btc_prior = btc_bars[:idx]
                        btc_trend_window = btc_prior[-trend_lookback:]
                        btc_breakout_window = btc_prior[-breakout_lookback:]
                        btc_trend_avg = mean(bar.close for bar in btc_trend_window)
                        btc_trend_ok = ((btc_bars[idx].close / btc_trend_avg) - 1) * 100 > 0 if btc_trend_avg else False
                        btc_breakout_ok = btc_bars[idx].close > max(bar.high for bar in btc_breakout_window)
                        if not (btc_trend_ok or btc_breakout_ok):
                            family_ok = False
                            reasons['leadership_block'] += 1
            if family in {'breakout_peer_confirmation'} and not _peer_confirmation_ok(candidate, symbol, idx, all_bars_by_symbol):
                family_ok = False
                reasons['peer_block'] += 1
            if family_ok:
                buy_cost_bps = _cost_bps(candidate, symbol, bar.timestamp, assumptions)
                entry_price = apply_execution_price(price, 'buy', slippage_bps=buy_cost_bps - assumptions.fee_bps, fee_bps=assumptions.fee_bps)
                open_trade = {
                    'symbol': symbol,
                    'entry_timestamp': bar.timestamp,
                    'entry_price': entry_price,
                    'entry_index': idx,
                    'size_notional_usd': position_size,
                    'session': _session_label(bar.timestamp),
                }
                reasons['entered'] += 1
        equity = cash
        if open_trade is not None:
            qty = open_trade['size_notional_usd'] / open_trade['entry_price'] if open_trade['entry_price'] else 0.0
            equity += qty * price - open_trade['size_notional_usd']
        equities.append(equity)
    if open_trade is not None:
        final = bars[-1]
        sell_cost_bps = _cost_bps(candidate, symbol, final.timestamp, assumptions)
        exit_price = apply_execution_price(final.close, 'sell', slippage_bps=sell_cost_bps - assumptions.fee_bps, fee_bps=assumptions.fee_bps)
        gross_return_pct = ((exit_price / open_trade['entry_price']) - 1) * 100 if open_trade['entry_price'] else 0.0
        cash += open_trade['size_notional_usd'] * (gross_return_pct / 100.0)
        trades.append({
            **open_trade,
            'exit_timestamp': final.timestamp,
            'exit_price': exit_price,
            'gross_return_pct': round(gross_return_pct, 6),
            'holding_bars': len(bars) - 1 - open_trade['entry_index'],
        })
        if equities:
            equities[-1] = cash
    peak = starting_cash_usd
    max_dd = 0.0
    for equity in equities:
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, ((peak - equity) / peak) * 100)
    session_stats: dict[str, dict[str, float]] = {}
    for trade in trades:
        bucket = session_stats.setdefault(trade['session'], {'trade_count': 0, 'avg_return_pct': 0.0})
        bucket['trade_count'] += 1
        bucket['avg_return_pct'] += trade['gross_return_pct']
    for bucket in session_stats.values():
        if bucket['trade_count']:
            bucket['avg_return_pct'] = round(bucket['avg_return_pct'] / bucket['trade_count'], 6)
    regime = _classify_regime(bars)
    longest_losing_streak = 0
    current_losing_streak = 0
    for trade in trades:
        if trade['gross_return_pct'] < 0:
            current_losing_streak += 1
            longest_losing_streak = max(longest_losing_streak, current_losing_streak)
        else:
            current_losing_streak = 0
    dominant_session_share = max((stats['trade_count'] for stats in session_stats.values()), default=0) / len(trades) if trades else 0.0
    return {
        'family': family,
        'symbol': symbol,
        'trade_count': len(trades),
        'total_return_pct': round(((cash / starting_cash_usd) - 1) * 100 if starting_cash_usd else 0.0, 6),
        'max_drawdown_pct': round(max_dd, 6),
        'win_rate_pct': round((sum(1 for trade in trades if trade['gross_return_pct'] > 0) / len(trades)) * 100, 6) if trades else 0.0,
        'avg_trade_return_pct': round(mean(trade['gross_return_pct'] for trade in trades), 6) if trades else 0.0,
        'session_stats': session_stats,
        'gate_counters': reasons,
        'regime': regime,
        'downside': {
            'worst_trade_return_pct': round(min((trade['gross_return_pct'] for trade in trades), default=0.0), 6),
            'longest_losing_streak': longest_losing_streak,
        },
        'concentration': {
            'dominant_session_share': round(dominant_session_share, 6),
        },
        'scenario': assumptions.scenario_name,
    }


def summarize_candidate_rows(candidate: dict[str, Any], rows: list[dict[str, Any]], stress_rows: list[dict[str, Any]], expected_symbols: list[str] | None = None) -> dict[str, Any]:
    candidate_id = build_candidate_id(candidate)
    baseline_summary = _aggregate_rows(rows, expected_symbols=expected_symbols)
    stress_summary = _aggregate_rows(stress_rows, expected_symbols=expected_symbols)
    score = (
        baseline_summary['avg_net_return_pct']
        + 0.35 * stress_summary['avg_net_return_pct']
        - 0.35 * baseline_summary['max_drawdown_pct']
        + 0.004 * baseline_summary['positive_windows']
        + 0.002 * stress_summary['positive_windows']
        - 0.18 * baseline_summary['dispersion']
        - 0.1 * baseline_summary['dominant_regime_share']
        - 0.08 * baseline_summary['session_concentration']
        - 0.05 * baseline_summary['longest_losing_streak']
        - 0.02 * max(0, 30 - baseline_summary['total_trades'])
    )
    summary = {
        **candidate,
        'candidate_id': candidate_id,
        'avg_net_return_pct': baseline_summary['avg_net_return_pct'],
        'stress_avg_net_return_pct': stress_summary['avg_net_return_pct'],
        'max_drawdown_pct': baseline_summary['max_drawdown_pct'],
        'worst_window_return_pct': baseline_summary['worst_window_return_pct'],
        'total_trades': baseline_summary['total_trades'],
        'positive_windows': baseline_summary['positive_windows'],
        'stress_positive_windows': stress_summary['positive_windows'],
        'per_asset_avg_return_pct': baseline_summary['per_asset_avg_return_pct'],
        'per_asset_trade_count': baseline_summary['per_asset_trade_count'],
        'dispersion': baseline_summary['dispersion'],
        'dominant_regime_share': baseline_summary['dominant_regime_share'],
        'session_trade_counts': baseline_summary['session_trade_counts'],
        'session_concentration': baseline_summary['session_concentration'],
        'longest_losing_streak': baseline_summary['longest_losing_streak'],
        'baseline_summary': baseline_summary,
        'stress_summary': stress_summary,
        'score': round(score, 6),
    }
    readiness_blockers = identify_readiness_blockers(summary)
    summary['readiness_blockers'] = readiness_blockers
    summary['operator_safe_summary_line'] = (
        f"{candidate_id} family={candidate['family']} base={baseline_summary['avg_net_return_pct']:.3f}% "
        f"stress={stress_summary['avg_net_return_pct']:.3f}% trades={baseline_summary['total_trades']} "
        f"blockers={len(readiness_blockers)}"
    )
    return summary

def candidate_survives(candidate_summary: dict[str, Any]) -> bool:
    return not identify_readiness_blockers(candidate_summary)


def run_autoresearch(
    config_path: str,
    json_out: str,
    symbols: list[str] | None = None,
    interval: str = '1h',
    period: str = '60d',
    search_space: dict[str, Any] | None = None,
    packet_root: str | Path | None = DEFAULT_PROMOTION_PACKET_ROOT,
    packet_limit: int = 10,
) -> dict[str, Any]:
    cfg = load_trading_config(config_path)
    symbols = symbols or list(cfg.intraday_engine.event_symbols or cfg.symbols)
    from trading.intraday_replay import load_intraday_bars

    search_space = search_space or {}
    bars_by_symbol = {symbol: load_intraday_bars(symbol, interval=interval, period=period) for symbol in symbols}
    bar_window_start = search_space.get('bar_window_start_fraction')
    bar_window_end = search_space.get('bar_window_end_fraction')
    if bar_window_start is not None or bar_window_end is not None:
        start_fraction = 0.0 if bar_window_start is None else float(bar_window_start)
        end_fraction = 1.0 if bar_window_end is None else float(bar_window_end)
        bars_by_symbol = {
            symbol: apply_bar_fraction_window(
                bars,
                start_fraction=start_fraction,
                end_fraction=end_fraction,
            )
            for symbol, bars in bars_by_symbol.items()
        }
        bar_window_evidence = {
            symbol: {
                'bar_count': len(bars),
                'first_timestamp': bars[0].timestamp if bars else None,
                'last_timestamp': bars[-1].timestamp if bars else None,
            }
            for symbol, bars in bars_by_symbol.items()
        }
    else:
        bar_window_evidence = None
    assumptions = default_execution_assumptions()
    baseline = assumptions['baseline']
    stress = assumptions['stress']

    families = search_space.get('families') or [
        'breakout_basic',
        'breakout_activity',
    ]
    session_windows = search_space.get('session_windows') or [
        ('europe_us_bridge', 12, 20),
        ('us_overlap', 13, 20),
        ('ny_open_focus', 14, 18),
        ('us_extended', 13, 22),
    ]
    compression_values = search_space.get('compression_values') or [1.5, 2.0]
    buffer_values = search_space.get('buffer_values') or [0.0, 0.1]
    stop_values = search_space.get('stop_values') or [1.0, 1.5]
    take_values = search_space.get('take_values') or [2.0, 3.0]
    hold_values = search_space.get('hold_values') or [4, 8]
    activity_values = search_space.get('activity_values') or [0.95, 1.0, 1.15]
    retest_values = search_space.get('retest_values') or [0.2]
    peer_confirmation_counts = search_space.get('peer_confirmation_counts') or [1, 2]
    peer_breakout_tolerances = search_space.get('peer_breakout_tolerances') or [0.25, 0.5]
    breakout_lookback_values = search_space.get('breakout_lookback_values') or [cfg.intraday_engine.breakout_lookback_bars]
    compression_lookback_values = search_space.get('compression_lookback_values') or [cfg.intraday_engine.compression_lookback_bars]
    trend_lookback_values = search_space.get('trend_lookback_values') or [cfg.intraday_engine.trend_lookback_bars]
    position_size_values = search_space.get('position_size_values') or [cfg.intraday_engine.position_size_notional_usd]
    exit_on_trend_break_values = search_space.get('exit_on_trend_break_values') or [cfg.intraday_engine.exit_on_trend_break]
    breakout_lookback_bars = int(breakout_lookback_values[0])
    compression_lookback_bars = int(compression_lookback_values[0])
    trend_lookback_bars = int(trend_lookback_values[0])
    position_size_notional_usd = float(position_size_values[0])
    exit_on_trend_break = bool(exit_on_trend_break_values[0])

    candidates = []
    for family in families:
        family_activity_values = activity_values if family in {'breakout_activity', 'breakout_retest_activity', 'breakout_leadership_activity', 'breakout_peer_confirmation'} else [1.0]
        family_retest_values = retest_values if family == 'breakout_retest_activity' else [0.2]
        family_peer_confirmation_counts = peer_confirmation_counts if family == 'breakout_peer_confirmation' else [1]
        family_peer_breakout_tolerances = peer_breakout_tolerances if family == 'breakout_peer_confirmation' else [0.25]
        for session_window_name, start, end in session_windows:
            for compression in compression_values:
                for buffer in buffer_values:
                    for stop in stop_values:
                        for take in take_values:
                            for hold in hold_values:
                                for activity in family_activity_values:
                                    for retest in family_retest_values:
                                        for peer_confirmation_min_count in family_peer_confirmation_counts:
                                            for peer_breakout_tolerance_pct in family_peer_breakout_tolerances:
                                                candidate = {
                                                    'family': family,
                                                    'session_window_name': session_window_name,
                                                    'session_start_hour_utc': start,
                                                    'session_end_hour_utc': end,
                                                    'compression_threshold_pct': compression,
                                                    'breakout_buffer_pct': buffer,
                                                    'stop_loss_pct': stop,
                                                    'take_profit_pct': take,
                                                    'max_holding_bars': hold,
                                                    'position_size_notional_usd': position_size_notional_usd,
                                                    'bar_interval': cfg.intraday_engine.bar_interval,
                                                    'lookback_bars': cfg.intraday_engine.lookback_bars,
                                                    'breakout_lookback_bars': breakout_lookback_bars,
                                                    'compression_lookback_bars': compression_lookback_bars,
                                                    'trend_lookback_bars': trend_lookback_bars,
                                                    'activity_ratio_threshold': activity,
                                                    'exit_on_trend_break': exit_on_trend_break,
                                                    'retest_tolerance_pct': retest,
                                                    'peer_confirmation_min_count': peer_confirmation_min_count,
                                                    'peer_breakout_tolerance_pct': peer_breakout_tolerance_pct,
                                                }
                                                if bar_window_start is not None or bar_window_end is not None:
                                                    candidate['bar_window_start_fraction'] = start_fraction
                                                    candidate['bar_window_end_fraction'] = end_fraction
                                                    candidate['research_window_stage'] = str(search_space.get('research_window_stage') or 'custom')
                                                explicit_candidate_id = search_space.get('candidate_id')
                                                if explicit_candidate_id:
                                                    candidate['candidate_id'] = str(explicit_candidate_id)
                                                baseline_rows = []
                                                stress_rows = []
                                                for symbol in symbols:
                                                    bars = bars_by_symbol[symbol]
                                                    for start_idx, end_idx, win_name in _window_slices(len(bars), 240, 120):
                                                        window_bars_by_symbol = {peer_symbol: peer_bars[start_idx:end_idx] for peer_symbol, peer_bars in bars_by_symbol.items()}
                                                        baseline_row = _simulate_candidate_on_window(candidate, symbol, window_bars_by_symbol[symbol], window_bars_by_symbol, baseline)
                                                        baseline_row['window_name'] = win_name
                                                        baseline_rows.append(baseline_row)
                                                        stress_row = _simulate_candidate_on_window(candidate, symbol, window_bars_by_symbol[symbol], window_bars_by_symbol, stress)
                                                        stress_row['window_name'] = win_name
                                                        stress_rows.append(stress_row)
                                                candidates.append(summarize_candidate_rows(candidate, baseline_rows, stress_rows, expected_symbols=symbols))
    candidates.sort(key=lambda item: item['score'], reverse=True)
    explicit_candidate_id = search_space.get('candidate_id')
    if explicit_candidate_id and len(candidates) > 1:
        raise ValueError('search_space.candidate_id requires a single-candidate search space')
    survivors = [candidate for candidate in candidates if candidate_survives(candidate)]
    payload = {
        'top_candidates': candidates[:25],
        'survivors': survivors[:10],
        'search_space': {
            'families': families,
            'candidate_count': len(candidates),
            'execution_scenarios': ['baseline', 'stress'],
            'session_windows': session_windows,
        },
    }
    if bar_window_start is not None or bar_window_end is not None:
        payload['search_space']['bar_window'] = {
            'start_fraction': start_fraction,
            'end_fraction': end_fraction,
            'stage': str(search_space.get('research_window_stage') or 'custom'),
            'per_symbol': bar_window_evidence,
        }
    if packet_root:
        packet_candidates = survivors[:packet_limit]
        if not packet_candidates:
            if search_space.get('candidate_id'):
                packet_candidates = candidates[:packet_limit]
            elif candidates:
                packet_candidates = candidates[:packet_limit]
        payload['packet_paths'] = write_candidate_packets(packet_candidates, packet_root, limit=packet_limit) if packet_candidates else []
    from trading.fast_desk_theory_engine import generate_theory_slate

    raw_theory_slate = generate_theory_slate(payload, symbols=symbols)
    payload['theory_slate'] = _sanitize_embedded_theory_slate(raw_theory_slate)
    json_out_path = Path(json_out)
    json_out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(json_out_path, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2)
    return payload


if __name__ == '__main__':
    out = run_autoresearch('/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml', '/home/marcu/.hermes/logs/intraday-autoresearch-strict.json', ['BTC-USD', 'ETH-USD', 'SOL-USD'])
    print(json.dumps({'survivor_count': len(out['survivors']), 'top': out['survivors'][:3]}, indent=2))
