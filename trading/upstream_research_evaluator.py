from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from trading.research_manifest import validate_research_manifest
from trading.upstream_research_scoring import extract_candidate_attribution, score_discovery_candidate
from trading.upstream_research_windowing import (
    apply_window_to_search_space,
    build_discovery_holdout_window_plan,
    discovery_window_from_plan,
)

DISCOVERY_PROMOTION_BOUNDARY = 'discovery_only_requires_holdout_before_shadow'
CURRENT_AUTORESEARCH_EVALUABLE_FAMILIES = {'breakout_basic', 'breakout_activity'}


class UnsupportedResearchFamilyError(ValueError):
    """Raised when a manifest family cannot be evaluated by the current deterministic replay adapter."""


def _single(value: Any, default: Any = None) -> Any:
    return value if value is not None else default


def manifest_to_autoresearch_search_space(manifest: dict[str, Any]) -> dict[str, Any]:
    normalized = validate_research_manifest(manifest)
    family = normalized['family']
    if family not in CURRENT_AUTORESEARCH_EVALUABLE_FAMILIES:
        raise UnsupportedResearchFamilyError(f'unsupported family for current evaluator: {family}')

    session = normalized['session_policy']
    entry = dict(normalized['entry_template']['parameters'])
    exit_params = dict(normalized['exit_template']['parameters'])
    risk = dict(normalized['risk_envelope'])
    return {
        'candidate_id': normalized['candidate_id'],
        'families': [family],
        'session_windows': [(session['name'], session['start_hour_utc'], session['end_hour_utc'])],
        'compression_values': [_single(entry.get('compression_threshold_pct'), 1.5)],
        'buffer_values': [_single(entry.get('breakout_buffer_pct'), 0.1)],
        'stop_values': [_single(exit_params.get('stop_loss_pct'), 1.0)],
        'take_values': [_single(exit_params.get('take_profit_pct'), 3.0)],
        'hold_values': [_single(exit_params.get('max_holding_bars'), 8)],
        'activity_values': [_single(entry.get('activity_ratio_threshold'), 1.0)],
        'retest_values': [_single(entry.get('retest_tolerance_pct'), 0.2)],
        'peer_confirmation_counts': [_single(entry.get('peer_confirmation_min_count'), 1)],
        'peer_breakout_tolerances': [_single(entry.get('peer_breakout_tolerance_pct'), 0.25)],
        'breakout_lookback_values': [_single(entry.get('breakout_lookback_bars'), 6)],
        'compression_lookback_values': [_single(entry.get('compression_lookback_bars'), 6)],
        'trend_lookback_values': [_single(entry.get('trend_lookback_bars'), 12)],
        'position_size_values': [_single(risk.get('max_notional_usd'), 50.0)],
        'exit_on_trend_break_values': [_single(exit_params.get('exit_on_trend_break'), True)],
    }


def _window_matches(actual: dict[str, Any] | None, expected: dict[str, Any]) -> bool:
    if not isinstance(actual, dict):
        return False
    for key in ('stage', 'interval', 'period'):
        if actual.get(key) != expected.get(key):
            return False
    for key in ('bar_fraction_start', 'bar_fraction_end'):
        try:
            actual_value = round(float(actual.get(key)), 6)
            expected_value = round(float(expected.get(key)), 6)
        except (TypeError, ValueError):
            return False
        if actual_value != expected_value:
            return False
    return True


def _discovery_output_rejection_reasons(
    top_candidates: list[dict[str, Any]],
    *,
    manifest: dict[str, Any],
    discovery_window: dict[str, Any],
) -> list[str]:
    if len(top_candidates) != 1:
        return ['discovery_candidate_count_not_one']
    candidate = top_candidates[0]
    reasons: list[str] = []
    if candidate.get('candidate_id') != manifest['candidate_id']:
        reasons.append('discovery_candidate_id_mismatch')
    if candidate.get('family') != manifest['family']:
        reasons.append('discovery_family_mismatch')
    candidate_window = {
        'stage': candidate.get('research_window_stage'),
        'interval': discovery_window.get('interval'),
        'period': discovery_window.get('period'),
        'bar_fraction_start': candidate.get('bar_window_start_fraction'),
        'bar_fraction_end': candidate.get('bar_window_end_fraction'),
    }
    if not _window_matches(candidate_window, discovery_window):
        reasons.append('discovery_window_mismatch')
    return reasons


def _unsupported_evaluation(manifest: dict[str, Any], reason: str = 'unsupported_family_for_current_evaluator') -> dict[str, Any]:
    normalized = validate_research_manifest(manifest)
    return {
        'packet_type': 'fast_desk_discovery_evaluation',
        'status': reason,
        'evaluation_stage': 'discovery',
        'promotion_boundary': DISCOVERY_PROMOTION_BOUNDARY,
        'manifest': normalized,
        'candidate_id': normalized['candidate_id'],
        'family': normalized['family'],
        'source_autoresearch_artifact': None,
        'candidate_summary': None,
        'score': None,
        'readiness_blockers': [],
        'rejection_reasons': [reason],
        'attribution': extract_candidate_attribution(None),
        'stability_context': {
            'status': 'pending_task_6_plateau_selector',
            'neighbor_candidate_ids': [],
        },
        'shadow_admissible': False,
        'requires_holdout': False,
        'recommended_next_action': 'add_deterministic_evaluator_support_or_reject_manifest',
    }


def evaluate_research_manifest_discovery(
    manifest: dict[str, Any],
    *,
    config_path: str,
    artifact_root: str | Path,
    interval: str = '1h',
    period: str = '60d',
    discovery_fraction: float = 0.67,
    run_autoresearch_func: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    normalized = validate_research_manifest(manifest)
    try:
        search_space = manifest_to_autoresearch_search_space(normalized)
    except UnsupportedResearchFamilyError:
        return _unsupported_evaluation(normalized)

    window_plan = build_discovery_holdout_window_plan(
        interval=interval,
        period=period,
        discovery_fraction=discovery_fraction,
    )
    discovery_window = discovery_window_from_plan(window_plan)
    search_space = apply_window_to_search_space(search_space, discovery_window)

    artifact_dir = Path(artifact_root) / normalized['candidate_id']
    artifact_dir.mkdir(parents=True, exist_ok=True)
    json_out = artifact_dir / 'discovery-autoresearch.json'
    if run_autoresearch_func is None:
        from trading.intraday_autoresearch import run_autoresearch as run_autoresearch_func

    payload = run_autoresearch_func(
        config_path,
        str(json_out),
        symbols=normalized['universe'],
        interval=interval,
        period=period,
        search_space=search_space,
        packet_root=None,
        packet_limit=0,
    )
    top_candidates = list((payload or {}).get('top_candidates') or [])
    candidate_summary = top_candidates[0] if top_candidates else None
    output_rejection_reasons = _discovery_output_rejection_reasons(
        top_candidates,
        manifest=normalized,
        discovery_window=discovery_window,
    )
    score = score_discovery_candidate(candidate_summary, filters=normalized['filters'])
    attribution = extract_candidate_attribution(candidate_summary)
    rejection_reasons = output_rejection_reasons + [
        reason for reason in score['rejection_reasons'] if reason not in output_rejection_reasons
    ]
    passed = score['status'] == 'discovery_passed_requires_holdout' and not output_rejection_reasons
    evaluation = {
        'packet_type': 'fast_desk_discovery_evaluation',
        'status': 'discovery_passed_requires_holdout' if passed else 'blocked',
        'evaluation_stage': 'discovery',
        'promotion_boundary': DISCOVERY_PROMOTION_BOUNDARY,
        'manifest': normalized,
        'candidate_id': normalized['candidate_id'],
        'family': normalized['family'],
        'source_autoresearch_artifact': str(json_out),
        'candidate_summary': candidate_summary,
        'window_plan': window_plan,
        'discovery_window': discovery_window,
        'discovery_window_evidence': ((payload or {}).get('search_space') or {}).get('bar_window'),
        'score': score['score'],
        'readiness_blockers': score['readiness_blockers'],
        'rejection_reasons': rejection_reasons,
        'attribution': attribution,
        'stability_context': {
            'status': 'pending_task_6_plateau_selector',
            'neighbor_candidate_ids': [],
        },
        'shadow_admissible': False,
        'requires_holdout': passed,
        'recommended_next_action': 'run_holdout_validation_before_shadow' if passed else 'revise_manifest_or_reject',
    }
    return json.loads(json.dumps(evaluation))


def evaluate_manifest_slate_discovery(
    manifests: list[dict[str, Any]],
    *,
    config_path: str,
    artifact_root: str | Path,
    json_out: str | Path | None = None,
    interval: str = '1h',
    period: str = '60d',
    discovery_fraction: float = 0.67,
    run_autoresearch_func: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    evaluations = [
        evaluate_research_manifest_discovery(
            manifest,
            config_path=config_path,
            artifact_root=artifact_root,
            interval=interval,
            period=period,
            discovery_fraction=discovery_fraction,
            run_autoresearch_func=run_autoresearch_func,
        )
        for manifest in manifests
    ]
    passed_count = sum(1 for item in evaluations if item['status'] == 'discovery_passed_requires_holdout')
    blocked_count = sum(1 for item in evaluations if item['status'] not in {'discovery_passed_requires_holdout'})
    payload = {
        'packet_type': 'fast_desk_discovery_evaluation_slate',
        'status': 'ready' if evaluations else 'empty',
        'promotion_boundary': DISCOVERY_PROMOTION_BOUNDARY,
        'manifest_count': len(manifests),
        'evaluation_count': len(evaluations),
        'passed_count': passed_count,
        'blocked_count': blocked_count,
        'shadow_admissible': False,
        'evaluations': evaluations,
        'recommended_next_action': 'run_holdout_validation_for_discovery_passes' if passed_count else 'revise_or_reject_blocked_manifests',
    }
    payload = json.loads(json.dumps(payload))
    if json_out:
        out_path = Path(json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return payload


__all__ = [
    'CURRENT_AUTORESEARCH_EVALUABLE_FAMILIES',
    'DISCOVERY_PROMOTION_BOUNDARY',
    'UnsupportedResearchFamilyError',
    'evaluate_manifest_slate_discovery',
    'evaluate_research_manifest_discovery',
    'manifest_to_autoresearch_search_space',
]
