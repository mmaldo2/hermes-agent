from __future__ import annotations

import json
from pathlib import Path
from statistics import pstdev
from typing import Any

from trading.upstream_research_validation import HOLDOUT_PASS_STATUS, HOLDOUT_PROMOTION_BOUNDARY

PLATEAU_PROMOTION_BOUNDARY = 'plateau_ranked_requires_packet_builder_before_shadow'

PARAMETER_TOLERANCES = {
    'compression_threshold_pct': 0.5,
    'breakout_buffer_pct': 0.1,
    'breakout_lookback_bars': 2.0,
    'compression_lookback_bars': 2.0,
    'trend_lookback_bars': 4.0,
    'activity_ratio_threshold': 0.2,
    'stop_loss_pct': 0.5,
    'take_profit_pct': 1.0,
    'max_holding_bars': 4.0,
}
BOOLEAN_PARAMETERS = {'exit_on_trend_break'}


def _json_safe(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload))


def _safe_float(value: Any, default: float | None = 0.0) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _round(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


def _write_json_if_requested(payload: dict[str, Any], json_out: str | Path | None) -> None:
    if not json_out:
        return
    out_path = Path(json_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def _manifest_parameter_vector(manifest: dict[str, Any]) -> dict[str, Any]:
    entry = dict((manifest.get('entry_template') or {}).get('parameters') or {})
    exit_params = dict((manifest.get('exit_template') or {}).get('parameters') or {})
    return {
        'compression_threshold_pct': entry.get('compression_threshold_pct'),
        'breakout_buffer_pct': entry.get('breakout_buffer_pct'),
        'breakout_lookback_bars': entry.get('breakout_lookback_bars'),
        'compression_lookback_bars': entry.get('compression_lookback_bars'),
        'trend_lookback_bars': entry.get('trend_lookback_bars'),
        'activity_ratio_threshold': entry.get('activity_ratio_threshold'),
        'stop_loss_pct': exit_params.get('stop_loss_pct'),
        'take_profit_pct': exit_params.get('take_profit_pct'),
        'max_holding_bars': exit_params.get('max_holding_bars'),
        'exit_on_trend_break': exit_params.get('exit_on_trend_break'),
    }


def _candidate_key(validation: dict[str, Any]) -> dict[str, Any]:
    manifest = validation.get('manifest') or {}
    session = manifest.get('session_policy') or {}
    regime = manifest.get('regime_target') or {}
    risk = manifest.get('risk_envelope') or {}
    return {
        'family': validation.get('family') or manifest.get('family'),
        'universe': tuple(sorted(manifest.get('universe') or [])),
        'session_name': session.get('name'),
        'session_start_hour_utc': session.get('start_hour_utc'),
        'session_end_hour_utc': session.get('end_hour_utc'),
        'regime_label': regime.get('label'),
        'risk_execution_profile': risk.get('execution_profile'),
        'risk_max_notional_usd': risk.get('max_notional_usd'),
        'risk_max_open_positions': risk.get('max_open_positions'),
    }


def _is_local_neighbor(left: dict[str, Any], right: dict[str, Any]) -> bool:
    if _candidate_key(left) != _candidate_key(right):
        return False
    left_params = _manifest_parameter_vector(left.get('manifest') or {})
    right_params = _manifest_parameter_vector(right.get('manifest') or {})
    difference_count = 0
    for key, tolerance in PARAMETER_TOLERANCES.items():
        left_raw = left_params.get(key)
        right_raw = right_params.get(key)
        if left_raw is None and right_raw is None:
            continue
        if left_raw is None or right_raw is None:
            return False
        left_value = _safe_float(left_raw, None)
        right_value = _safe_float(right_raw, None)
        if left_value is None or right_value is None:
            return False
        difference = abs(left_value - right_value)
        if difference > tolerance:
            return False
        if difference > 0:
            difference_count += 1
    for key in BOOLEAN_PARAMETERS:
        left_value = left_params.get(key)
        right_value = right_params.get(key)
        if left_value is None and right_value is None:
            continue
        if left_value is None or right_value is None:
            return False
        if bool(left_value) != bool(right_value):
            return False
    return 0 < difference_count <= 2


def _holdout_score(validation: dict[str, Any]) -> float | None:
    if validation.get('score') is not None:
        return _safe_float(validation.get('score'), None)
    summary = validation.get('candidate_summary') or {}
    return _safe_float(summary.get('score'), None)


def _is_holdout_passed(validation: dict[str, Any]) -> bool:
    return validation.get('status') == HOLDOUT_PASS_STATUS and not validation.get('rejection_reasons')


def _cross_symbol_summary(validation: dict[str, Any]) -> dict[str, Any]:
    summary = validation.get('candidate_summary') or {}
    baseline = summary.get('baseline_summary') or summary
    per_asset_avg = dict(baseline.get('per_asset_avg_return_pct') or {})
    values = [_safe_float(value, None) for value in per_asset_avg.values()]
    numeric_values = [value for value in values if value is not None]
    return {
        'symbol_count': len(per_asset_avg),
        'symbols': sorted(per_asset_avg),
        'min_holdout_avg_return_pct': _round(min(numeric_values)) if numeric_values else None,
        'max_holdout_avg_return_pct': _round(max(numeric_values)) if numeric_values else None,
        'dispersion': _round(pstdev(numeric_values)) if len(numeric_values) > 1 else 0.0,
    }


def _discovery_holdout_summary(validation: dict[str, Any]) -> dict[str, Any]:
    discovery_summary = validation.get('discovery_evaluation_summary') or {}
    discovery_score = _safe_float(discovery_summary.get('score'), None)
    holdout_score = _holdout_score(validation)
    if discovery_score is None or holdout_score is None:
        delta = None
    else:
        delta = holdout_score - discovery_score
    return {
        'discovery_score': _round(discovery_score),
        'holdout_score': _round(holdout_score),
        'score_delta': _round(delta),
    }


def _sensitivity_summary(validation: dict[str, Any], passing_neighbors: list[dict[str, Any]]) -> dict[str, Any]:
    holdout_score = _holdout_score(validation)
    neighbor_scores = [_holdout_score(neighbor) for neighbor in passing_neighbors]
    numeric_neighbor_scores = [score for score in neighbor_scores if score is not None]
    if holdout_score is None or not numeric_neighbor_scores:
        max_gap = None
    else:
        max_gap = max(abs(holdout_score - score) for score in numeric_neighbor_scores)
    if numeric_neighbor_scores:
        score_range: list[float | None] = [_round(min(numeric_neighbor_scores)), _round(max(numeric_neighbor_scores))]
        dispersion = pstdev(numeric_neighbor_scores) if len(numeric_neighbor_scores) > 1 else 0.0
    else:
        score_range = [None, None]
        dispersion = None
    return {
        'neighbor_score_range': score_range,
        'max_neighbor_score_gap': _round(max_gap),
        'neighbor_score_dispersion': _round(dispersion),
    }


def _plateau_status(
    validation: dict[str, Any],
    *,
    passing_neighbor_count: int,
    failed_neighbor_count: int,
    min_passing_neighbors: int,
) -> tuple[str, list[str], bool]:
    if not _is_holdout_passed(validation):
        return 'holdout_not_passed', ['holdout_not_passed'], False
    rejection_reasons: list[str] = []
    if passing_neighbor_count == 0 and failed_neighbor_count == 0:
        rejection_reasons.append('isolated_point_winner')
        return 'isolated_point_winner', rejection_reasons, False
    if passing_neighbor_count < min_passing_neighbors:
        rejection_reasons.append('insufficient_passing_neighbors')
    if failed_neighbor_count:
        rejection_reasons.append('failed_neighbors_present')
    if rejection_reasons:
        return 'weak_neighborhood', rejection_reasons, False
    return 'stable_plateau', [], True


def _plateau_score(
    validation: dict[str, Any],
    *,
    passing_neighbor_count: int,
    failed_neighbor_count: int,
    plateau_admissible: bool,
) -> float | None:
    holdout_score = _holdout_score(validation)
    if holdout_score is None:
        return None
    score = holdout_score + (0.25 * min(passing_neighbor_count, 3)) - (0.40 * failed_neighbor_count)
    if not plateau_admissible:
        score -= 0.75
    return _round(score)


def _rank_key(row: dict[str, Any]) -> tuple[int, float, float, str]:
    plateau_score = row.get('plateau_score')
    holdout_score = row.get('holdout_score')
    return (
        1 if row.get('plateau_admissible') else 0,
        float(plateau_score) if plateau_score is not None else -999999.0,
        float(holdout_score) if holdout_score is not None else -999999.0,
        str(row.get('candidate_id') or ''),
    )


def _invalid_holdout_slate_packet(holdout_slate: dict[str, Any], json_out: str | Path | None) -> dict[str, Any]:
    payload = {
        'packet_type': 'fast_desk_plateau_selection',
        'status': 'invalid_holdout_slate',
        'promotion_boundary': PLATEAU_PROMOTION_BOUNDARY,
        'source_holdout_packet_type': holdout_slate.get('packet_type'),
        'source_holdout_status': holdout_slate.get('status'),
        'candidate_count': 0,
        'holdout_passed_count': 0,
        'stable_plateau_count': 0,
        'selected_candidate_ids': [],
        'rankings': [],
        'rejection_reasons': ['invalid_holdout_slate_contract'],
        'recommended_next_action': 'reject_before_packet_builder',
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


def select_holdout_plateaus(
    holdout_slate: dict[str, Any],
    *,
    json_out: str | Path | None = None,
    min_passing_neighbors: int = 2,
    max_selected: int = 5,
) -> dict[str, Any]:
    if (
        holdout_slate.get('packet_type') != 'fast_desk_holdout_validation_slate'
        or holdout_slate.get('status') not in {'ready', 'empty'}
        or holdout_slate.get('promotion_boundary') != HOLDOUT_PROMOTION_BOUNDARY
    ):
        return _invalid_holdout_slate_packet(holdout_slate, json_out)

    validations = list(holdout_slate.get('validations') or [])
    rows: list[dict[str, Any]] = []
    for index, validation in enumerate(validations):
        neighbors = [
            other
            for other_index, other in enumerate(validations)
            if other_index != index and _is_local_neighbor(validation, other)
        ]
        passing_neighbors = [neighbor for neighbor in neighbors if _is_holdout_passed(neighbor)]
        failed_neighbors = [neighbor for neighbor in neighbors if not _is_holdout_passed(neighbor)]
        status, rejection_reasons, plateau_admissible = _plateau_status(
            validation,
            passing_neighbor_count=len(passing_neighbors),
            failed_neighbor_count=len(failed_neighbors),
            min_passing_neighbors=min_passing_neighbors,
        )
        holdout_score = _holdout_score(validation)
        row = {
            'candidate_id': validation.get('candidate_id'),
            'family': validation.get('family'),
            'source_holdout_status': validation.get('status'),
            'plateau_status': status,
            'plateau_admissible': plateau_admissible,
            'shadow_admissible': False,
            'holdout_score': _round(holdout_score),
            'plateau_score': _plateau_score(
                validation,
                passing_neighbor_count=len(passing_neighbors),
                failed_neighbor_count=len(failed_neighbors),
                plateau_admissible=plateau_admissible,
            ),
            'neighbor_candidate_ids': [neighbor.get('candidate_id') for neighbor in neighbors],
            'passing_neighbor_candidate_ids': [neighbor.get('candidate_id') for neighbor in passing_neighbors],
            'failed_neighbor_candidate_ids': [neighbor.get('candidate_id') for neighbor in failed_neighbors],
            'passing_neighbor_count': len(passing_neighbors),
            'failed_neighbor_count': len(failed_neighbors),
            'rejection_reasons': rejection_reasons,
            'stability_summary': {
                'parameter_stability': 'stable_neighborhood' if plateau_admissible else status,
                'min_passing_neighbors': min_passing_neighbors,
                'passing_neighbor_count': len(passing_neighbors),
                'failed_neighbor_count': len(failed_neighbors),
            },
            'sensitivity_summary': _sensitivity_summary(validation, passing_neighbors),
            'discovery_holdout_summary': _discovery_holdout_summary(validation),
            'cross_symbol_summary': _cross_symbol_summary(validation),
            'recommended_next_action': 'candidate_region_ready_for_packet_builder' if plateau_admissible else 'reject_before_packet_builder',
        }
        rows.append(row)

    rows.sort(key=_rank_key, reverse=True)
    selected_candidate_ids = [row['candidate_id'] for row in rows if row['plateau_admissible']][:max_selected]
    stable_plateau_count = sum(1 for row in rows if row['plateau_admissible'])
    payload = {
        'packet_type': 'fast_desk_plateau_selection',
        'status': 'ready' if validations else 'empty',
        'promotion_boundary': PLATEAU_PROMOTION_BOUNDARY,
        'source_holdout_packet_type': holdout_slate.get('packet_type'),
        'source_holdout_status': holdout_slate.get('status'),
        'candidate_count': len(validations),
        'holdout_passed_count': sum(1 for validation in validations if _is_holdout_passed(validation)),
        'stable_plateau_count': stable_plateau_count,
        'selected_candidate_ids': selected_candidate_ids,
        'selection_rule': 'selected_candidate_ids_only_plateau_admissible_ranked_before_non_admissible_rows',
        'parameter_tolerances': dict(PARAMETER_TOLERANCES),
        'rankings': rows,
        'recommended_next_action': 'build_packets_for_stable_plateaus' if selected_candidate_ids else 'no_stable_plateaus_for_packet_builder',
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


__all__ = [
    'PLATEAU_PROMOTION_BOUNDARY',
    'select_holdout_plateaus',
]
