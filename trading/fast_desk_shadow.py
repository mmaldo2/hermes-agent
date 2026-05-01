from __future__ import annotations

import json
import tempfile
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

from trading.config import TradingConfig, load_trading_config, validate_trading_config
from trading.db import init_db
from trading.market_data import MarketDataProvider, YFinanceMarketData
from trading.models import MarketEvent
from trading.strategies.breakout_activity import BreakoutActivityStrategy
from trading.strategies.intraday_breakout_v1 import IntradayBreakoutV1Strategy

DEFAULT_FAST_DESK_SHADOW_REGISTRY = Path('/mnt/c/Users/marcu/.hermes/trading/fast-desk-shadow-candidates.yaml')
DEFAULT_FAST_DESK_BASELINE_CONFIG = Path('/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml')
DEFAULT_FAST_DESK_SHADOW_JSON_OUTPUT = Path.home() / '.hermes' / 'logs' / 'fast-desk-shadow-parent-latest.json'


FAMILY_TO_STRATEGY_NAME = {
    'breakout_basic': 'intraday_breakout_v1',
    'breakout_activity': 'breakout_activity',
}

REQUIRED_FROZEN_PARAMETER_FIELDS = {
    'session_start_hour_utc',
    'session_end_hour_utc',
    'compression_threshold_pct',
    'breakout_buffer_pct',
    'stop_loss_pct',
    'take_profit_pct',
    'max_holding_bars',
    'position_size_notional_usd',
    'bar_interval',
    'lookback_bars',
    'breakout_lookback_bars',
    'compression_lookback_bars',
    'trend_lookback_bars',
}

REQUIRED_FROZEN_PARAMETER_FIELDS_BY_FAMILY = {
    'breakout_activity': {'activity_ratio_threshold'},
}

REQUIRED_PACKET_TOP_LEVEL_FIELDS = {'candidate_id', 'family', 'frozen_parameters'}
SHADOW_ADMISSION_PROMOTION_BOUNDARIES = {
    'controller_shadow_admitted_exact_candidate_v1',
    'operator_shadow_admitted_exact_candidate_v1',
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_shadow_registry(path: str | Path = DEFAULT_FAST_DESK_SHADOW_REGISTRY) -> list[dict[str, Any]]:
    registry_path = Path(path)
    if not registry_path.exists():
        return []
    raw = yaml.safe_load(registry_path.read_text(encoding='utf-8')) or {}
    if not isinstance(raw, dict):
        return []
    candidates = raw.get('candidates') or []
    return [dict(candidate) for candidate in candidates if isinstance(candidate, dict)]


def _load_packet(packet_path: str | Path) -> dict[str, Any]:
    try:
        return json.loads(Path(packet_path).read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise ValueError(f'invalid packet json: {packet_path}') from exc


def _strategy_name_for_family(family: str | None) -> str | None:
    if not family:
        return None
    return FAMILY_TO_STRATEGY_NAME.get(str(family).strip().lower())


def _strategy_for_name(strategy_name: str):
    if strategy_name == 'intraday_breakout_v1':
        return IntradayBreakoutV1Strategy
    if strategy_name == 'breakout_activity':
        return BreakoutActivityStrategy
    return None


class ShadowSequenceMarketData:
    def __init__(self, closes_by_symbol: dict[str, list[float]], volumes_by_symbol: dict[str, list[float]]):
        self.closes_by_symbol = closes_by_symbol
        self.volumes_by_symbol = volumes_by_symbol
        self.current_index_by_symbol = {symbol: 0 for symbol in closes_by_symbol}

    def get_recent_closes(self, symbol: str, interval: str, lookback_bars: int) -> list[float]:
        idx = self.current_index_by_symbol.get(symbol, len(self.closes_by_symbol[symbol]) - 1)
        return list(self.closes_by_symbol[symbol][: idx + 1][-lookback_bars:])

    def get_recent_volumes(self, symbol: str, interval: str, lookback_bars: int) -> list[float]:
        idx = self.current_index_by_symbol.get(symbol, len(self.volumes_by_symbol[symbol]) - 1)
        return list(self.volumes_by_symbol[symbol][: idx + 1][-lookback_bars:])

    def get_latest_price(self, symbol: str) -> float:
        idx = self.current_index_by_symbol.get(symbol, len(self.closes_by_symbol[symbol]) - 1)
        return float(self.closes_by_symbol[symbol][idx])


def _apply_shadow_intents(db, intents, market_price: float, event_time: str) -> None:
    for intent in intents:
        existing = db.fetchone('SELECT quantity FROM positions WHERE symbol=? AND ABS(quantity) > 0.0000001', (intent.symbol,))
        if intent.intent_type == 'enter' and intent.side == 'buy':
            if existing is not None:
                continue
            size_notional = float(intent.size_notional_usd or 0.0)
            quantity = (size_notional / market_price) if market_price and size_notional > 0 else 0.0
            if quantity <= 0:
                continue
            db.execute(
                'INSERT OR REPLACE INTO positions(symbol, quantity, avg_cost, market_price, market_value, unrealized_pnl, opened_at, updated_at) VALUES(?,?,?,?,?,?,?,?)',
                (intent.symbol, quantity, market_price, market_price, quantity * market_price, 0.0, event_time, event_time),
            )
        elif intent.intent_type == 'exit' and intent.side == 'sell' and existing is not None:
            db.execute('DELETE FROM positions WHERE symbol=?', (intent.symbol,))


def _validate_packet(packet: dict[str, Any]) -> list[str]:
    missing_top = sorted(field for field in REQUIRED_PACKET_TOP_LEVEL_FIELDS if field not in packet or packet.get(field) in (None, '', {}))
    frozen = dict(packet.get('frozen_parameters') or {})
    family = str(packet.get('family') or frozen.get('family') or '').strip().lower()
    required = set(REQUIRED_FROZEN_PARAMETER_FIELDS)
    required.update(REQUIRED_FROZEN_PARAMETER_FIELDS_BY_FAMILY.get(family, set()))
    missing = sorted(field for field in required if field not in frozen)
    return missing_top + missing


def _shadow_admission_rejection_reason(packet: dict[str, Any]) -> str | None:
    if packet.get('shadow_admissible') is not True:
        return 'shadow_admissible_not_true'
    promotion_boundary = str(packet.get('promotion_boundary') or '').strip()
    if promotion_boundary not in SHADOW_ADMISSION_PROMOTION_BOUNDARIES:
        return 'promotion_boundary_not_shadow_admitted'
    return None


def _apply_packet_overrides(cfg: TradingConfig, packet: dict[str, Any]) -> TradingConfig:
    patched = deepcopy(cfg)
    frozen = dict(packet.get('frozen_parameters') or {})
    family = str(packet.get('family') or frozen.get('family') or '').strip().lower()
    mapped_strategy = _strategy_name_for_family(family)
    if mapped_strategy:
        patched.intraday_engine.strategy_name = mapped_strategy
    for field_name in [
        'session_start_hour_utc',
        'session_end_hour_utc',
        'compression_threshold_pct',
        'breakout_buffer_pct',
        'bar_interval',
        'lookback_bars',
        'breakout_lookback_bars',
        'compression_lookback_bars',
        'trend_lookback_bars',
        'activity_ratio_threshold',
        'position_size_notional_usd',
        'stop_loss_pct',
        'take_profit_pct',
        'exit_on_trend_break',
    ]:
        if field_name in frozen:
            target_name = field_name
            if field_name == 'stop_loss_pct':
                target_name = 'exit_stop_loss_pct'
            elif field_name == 'take_profit_pct':
                target_name = 'exit_take_profit_pct'
            setattr(patched.intraday_engine, target_name, frozen[field_name])
    if 'max_holding_bars' in frozen:
        patched.intraday_engine.max_holding_hours = int(frozen['max_holding_bars'])
    validate_trading_config(patched)
    return patched


def evaluate_registry_candidate(
    candidate: dict[str, Any],
    provider: MarketDataProvider | None = None,
    event_time: str | None = None,
) -> dict[str, Any]:
    provider = provider or YFinanceMarketData()
    candidate_id = str(candidate.get('candidate_id') or 'unknown-candidate')
    enabled = bool(candidate.get('enabled', True))
    family = str(candidate.get('family') or '').strip().lower() or None
    config_path_raw = candidate.get('config_path') or DEFAULT_FAST_DESK_BASELINE_CONFIG
    config_path = Path(str(config_path_raw))
    packet_path_raw = candidate.get('packet_path')
    packet_path = Path(str(packet_path_raw)) if packet_path_raw else None
    if not enabled:
        return {
            'candidate_id': candidate_id,
            'enabled': enabled,
            'family': family,
            'status': 'disabled',
            'notes': str(candidate.get('notes') or ''),
        }
    if not config_path.exists():
        return {
            'candidate_id': candidate_id,
            'enabled': enabled,
            'family': family,
            'status': 'missing_config',
            'config_path': str(config_path),
            'notes': str(candidate.get('notes') or ''),
        }

    cfg = load_trading_config(config_path)
    packet = None
    if packet_path is not None:
        if not packet_path.exists():
            return {
                'candidate_id': candidate_id,
                'enabled': enabled,
                'family': family,
                'status': 'missing_packet',
                'config_path': str(config_path),
                'packet_path': str(packet_path),
                'notes': str(candidate.get('notes') or ''),
            }
        try:
            packet = _load_packet(packet_path)
        except ValueError:
            return {
                'candidate_id': candidate_id,
                'enabled': enabled,
                'family': family,
                'status': 'invalid_packet',
                'config_path': str(config_path),
                'packet_path': str(packet_path),
                'notes': str(candidate.get('notes') or ''),
            }
        packet_candidate_id = str(packet.get('candidate_id') or '').strip()
        if packet_candidate_id and packet_candidate_id != candidate_id:
            return {
                'candidate_id': candidate_id,
                'enabled': enabled,
                'family': family,
                'status': 'packet_id_mismatch',
                'config_path': str(config_path),
                'packet_path': str(packet_path),
                'packet_candidate_id': packet_candidate_id,
                'notes': str(candidate.get('notes') or ''),
            }
        missing_fields = _validate_packet(packet)
        if missing_fields:
            return {
                'candidate_id': candidate_id,
                'enabled': enabled,
                'family': family,
                'status': 'incomplete_packet',
                'config_path': str(config_path),
                'packet_path': str(packet_path),
                'missing_packet_fields': missing_fields,
                'notes': str(candidate.get('notes') or ''),
            }
        packet_family = str(packet.get('family') or '').strip().lower()
        registry_family = str(family or '').strip().lower()
        if registry_family and packet_family and registry_family != packet_family:
            return {
                'candidate_id': candidate_id,
                'enabled': enabled,
                'family': family,
                'status': 'packet_family_mismatch',
                'config_path': str(config_path),
                'packet_path': str(packet_path),
                'packet_family': packet_family,
                'notes': str(candidate.get('notes') or ''),
            }
        family = packet_family or family
        mapped_strategy = _strategy_name_for_family(family)
        if family and mapped_strategy is None:
            return {
                'candidate_id': candidate_id,
                'enabled': enabled,
                'family': family,
                'status': 'runtime_unavailable',
                'strategy_name': str(packet.get('family') or family),
                'config_path': str(config_path),
                'packet_path': str(packet_path),
                'notes': str(candidate.get('notes') or ''),
            }
        admission_rejection_reason = _shadow_admission_rejection_reason(packet)
        if admission_rejection_reason:
            return {
                'candidate_id': candidate_id,
                'enabled': enabled,
                'family': family,
                'status': 'packet_not_shadow_admitted',
                'config_path': str(config_path),
                'packet_path': str(packet_path),
                'packet_shadow_admissible': packet.get('shadow_admissible'),
                'packet_promotion_boundary': str(packet.get('promotion_boundary') or ''),
                'rejection_reasons': [admission_rejection_reason],
                'required_promotion_boundaries': sorted(SHADOW_ADMISSION_PROMOTION_BOUNDARIES),
                'notes': str(candidate.get('notes') or ''),
            }
        cfg = _apply_packet_overrides(cfg, packet)

    strategy_name = str((_strategy_name_for_family(family) if packet_path is not None else None) or candidate.get('strategy_name') or cfg.intraday_engine.strategy_name or _strategy_name_for_family(family) or '').strip().lower()
    strategy_cls = _strategy_for_name(strategy_name)
    if strategy_cls is None:
        return {
            'candidate_id': candidate_id,
            'enabled': enabled,
            'family': family,
            'status': 'runtime_unavailable',
            'strategy_name': strategy_name,
            'config_path': str(config_path),
            'packet_path': str(packet_path) if packet_path else None,
            'notes': str(candidate.get('notes') or ''),
        }

    event_time = event_time or _utc_now_iso()
    signal_counts: dict[str, int] = {}
    latest_signal_by_symbol: dict[str, str] = {}
    intent_count = 0
    symbols = list(cfg.intraday_engine.event_symbols or cfg.symbols)
    history_bars = max(
        int(cfg.intraday_engine.lookback_bars),
        int(cfg.intraday_engine.breakout_lookback_bars) + 2,
        int(cfg.intraday_engine.compression_lookback_bars) + 2,
        int(cfg.intraday_engine.trend_lookback_bars) + 1,
    )
    closes_by_symbol = {symbol: provider.get_recent_closes(symbol, cfg.intraday_engine.bar_interval, history_bars) for symbol in symbols}
    volumes_by_symbol = {symbol: provider.get_recent_volumes(symbol, cfg.intraday_engine.bar_interval, history_bars) for symbol in symbols}
    sequence_provider = ShadowSequenceMarketData(closes_by_symbol, volumes_by_symbol)
    base_dt = datetime.fromisoformat(event_time.replace('Z', '+00:00'))
    with tempfile.TemporaryDirectory() as tmpdir:
        db = init_db(Path(tmpdir) / 'fast-desk-shadow.sqlite3')
        try:
            strategy = strategy_cls(sequence_provider)
            sequence_num = 0
            for symbol in symbols:
                latest_signal = 'no_signal'
                closes = closes_by_symbol[symbol]
                start_dt = base_dt - timedelta(hours=max(0, len(closes) - 1))
                for idx, price in enumerate(closes):
                    sequence_provider.current_index_by_symbol[symbol] = idx
                    sequence_num += 1
                    bar_event_time = (start_dt + timedelta(hours=idx)).isoformat()
                    signals, intents = strategy.on_market_event(
                        cfg,
                        db,
                        MarketEvent(symbol=symbol, price=float(price), event_time=bar_event_time, sequence=sequence_num),
                    )
                    if signals:
                        latest_signal = signals[0].signal_type
                        for signal in signals:
                            signal_counts[signal.signal_type] = signal_counts.get(signal.signal_type, 0) + 1
                    else:
                        signal_counts['no_signal'] = signal_counts.get('no_signal', 0) + 1
                    intent_count += len(intents)
                    if intents:
                        _apply_shadow_intents(db, intents, float(price), bar_event_time)
                latest_signal_by_symbol[symbol] = latest_signal
        finally:
            db.close()

    return {
        'candidate_id': candidate_id,
        'enabled': enabled,
        'family': family,
        'status': 'evaluated',
        'strategy_name': strategy_name,
        'config_path': str(config_path),
        'packet_path': str(packet_path) if packet_path else None,
        'symbols': symbols,
        'intent_count': intent_count,
        'signal_counts': signal_counts,
        'latest_signal_by_symbol': latest_signal_by_symbol,
        'notes': str(candidate.get('notes') or ''),
    }


def run_fast_desk_shadow_cycle(
    registry_path: str | Path = DEFAULT_FAST_DESK_SHADOW_REGISTRY,
    json_out: str | Path = DEFAULT_FAST_DESK_SHADOW_JSON_OUTPUT,
    provider: MarketDataProvider | None = None,
    event_time: str | None = None,
) -> dict[str, Any]:
    candidates = load_shadow_registry(registry_path)
    results = []
    for candidate in candidates:
        try:
            results.append(evaluate_registry_candidate(candidate, provider=provider, event_time=event_time))
        except Exception as exc:
            results.append({
                'candidate_id': str(candidate.get('candidate_id') or 'unknown-candidate'),
                'enabled': bool(candidate.get('enabled', True)),
                'family': str(candidate.get('family') or '').strip().lower() or None,
                'status': 'evaluation_error',
                'error': str(exc),
                'notes': str(candidate.get('notes') or ''),
            })
    payload = {
        'generated_at': event_time or _utc_now_iso(),
        'registry_path': str(Path(registry_path)),
        'candidate_count': len(results),
        'active_count': sum(1 for item in results if item.get('status') == 'evaluated'),
        'candidates': results,
    }
    out_path = Path(json_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2), encoding='utf-8')
    return payload


if __name__ == '__main__':
    payload = run_fast_desk_shadow_cycle()
    print(json.dumps({'candidate_count': payload['candidate_count'], 'active_count': payload['active_count']}, indent=2))
