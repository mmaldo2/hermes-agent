from __future__ import annotations

from typing import Any


def _safe_float(value: Any, default: float | None = 0.0) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int | None = 0) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _append_once(values: list[str], value: str) -> None:
    if value not in values:
        values.append(value)


def _filter_rejection_reasons(candidate_summary: dict[str, Any], filters: list[dict[str, Any]]) -> list[str]:
    reasons: list[str] = []
    for manifest_filter in filters:
        filter_id = str(manifest_filter.get('filter_id') or '')
        parameters = manifest_filter.get('parameters') or {}
        if filter_id == 'min_trade_count':
            min_trades = _safe_int(parameters.get('min_trades'), None)
            total_trades = _safe_int(candidate_summary.get('total_trades'), None)
            if min_trades is not None and (total_trades is None or total_trades < min_trades):
                _append_once(reasons, 'min_trade_count_not_met')
        elif filter_id == 'stress_positive_required':
            threshold = _safe_float(parameters.get('min_stress_avg_net_return_pct'), 0.0)
            stress_value = _safe_float(candidate_summary.get('stress_avg_net_return_pct'), None)
            if stress_value is None:
                _append_once(reasons, 'missing_stress_avg_net_return_pct')
            elif threshold is not None and stress_value <= threshold:
                _append_once(reasons, 'stress_non_positive')
    return reasons


def score_discovery_candidate(
    candidate_summary: dict[str, Any] | None,
    *,
    filters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not candidate_summary:
        return {
            'status': 'no_candidate_summary',
            'score': None,
            'readiness_blockers': [],
            'rejection_reasons': ['no_candidate_summary'],
            'requires_holdout': False,
        }

    blockers = [str(blocker) for blocker in (candidate_summary.get('readiness_blockers') or [])]
    rejection_reasons = list(blockers)

    total_trades = _safe_int(candidate_summary.get('total_trades'), None)
    if total_trades is None:
        _append_once(rejection_reasons, 'missing_total_trades')
    elif total_trades <= 0:
        _append_once(rejection_reasons, 'no_trades')

    baseline_avg = _safe_float(candidate_summary.get('avg_net_return_pct'), None)
    if baseline_avg is None:
        _append_once(rejection_reasons, 'missing_avg_net_return_pct')
    elif baseline_avg <= 0:
        _append_once(rejection_reasons, 'baseline_non_positive')

    stress_avg = _safe_float(candidate_summary.get('stress_avg_net_return_pct'), None)
    if stress_avg is None:
        _append_once(rejection_reasons, 'missing_stress_avg_net_return_pct')
    elif stress_avg <= 0:
        _append_once(rejection_reasons, 'stress_non_positive')

    for reason in _filter_rejection_reasons(candidate_summary, filters or []):
        _append_once(rejection_reasons, reason)

    passed = not rejection_reasons
    return {
        'status': 'discovery_passed_requires_holdout' if passed else 'blocked',
        'score': candidate_summary.get('score'),
        'readiness_blockers': blockers,
        'rejection_reasons': rejection_reasons,
        'requires_holdout': passed,
    }


def extract_candidate_attribution(candidate_summary: dict[str, Any] | None) -> dict[str, Any]:
    if not candidate_summary:
        return {
            'per_symbol': {},
            'per_session_trade_count': {},
            'per_regime_trade_count': {},
            'stress_per_symbol': {},
        }

    baseline = candidate_summary.get('baseline_summary') or candidate_summary
    stress = candidate_summary.get('stress_summary') or {}
    asset_avgs = baseline.get('per_asset_avg_return_pct') or candidate_summary.get('per_asset_avg_return_pct') or {}
    asset_trades = baseline.get('per_asset_trade_count') or candidate_summary.get('per_asset_trade_count') or {}
    stress_asset_avgs = stress.get('per_asset_avg_return_pct') or {}
    stress_asset_trades = stress.get('per_asset_trade_count') or {}

    symbols = sorted(set(asset_avgs) | set(asset_trades))
    stress_symbols = sorted(set(stress_asset_avgs) | set(stress_asset_trades))
    return {
        'per_symbol': {
            symbol: {
                'avg_return_pct': asset_avgs.get(symbol),
                'trade_count': asset_trades.get(symbol, 0),
            }
            for symbol in symbols
        },
        'per_session_trade_count': dict(baseline.get('session_trade_counts') or {}),
        'per_regime_trade_count': dict(baseline.get('regime_counts') or {}),
        'stress_per_symbol': {
            symbol: {
                'avg_return_pct': stress_asset_avgs.get(symbol),
                'trade_count': stress_asset_trades.get(symbol, 0),
            }
            for symbol in stress_symbols
        },
    }


__all__ = ['extract_candidate_attribution', 'score_discovery_candidate']
