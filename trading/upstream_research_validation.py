from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from trading.research_manifest import validate_research_manifest
from trading.upstream_research_evaluator import manifest_to_autoresearch_search_space
from trading.upstream_research_scoring import extract_candidate_attribution, score_discovery_candidate
from trading.upstream_research_windowing import (
    apply_window_to_search_space,
    build_discovery_holdout_window_plan,
    discovery_window_from_plan,
    holdout_window_from_plan,
)

HOLDOUT_PROMOTION_BOUNDARY = 'holdout_validated_before_shadow'
DISCOVERY_PASS_STATUS = 'discovery_passed_requires_holdout'
HOLDOUT_PASS_STATUS = 'holdout_passed_requires_plateau'
HOLDOUT_FAIL_STATUS = 'holdout_failed'
HOLDOUT_INELIGIBLE_STATUS = 'not_eligible_for_holdout'


def _json_safe(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload))


def _write_json_if_requested(payload: dict[str, Any], json_out: str | Path | None) -> None:
    if not json_out:
        return
    out_path = Path(json_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n', encoding='utf-8')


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


def _discovery_evaluation_summary(evaluation: dict[str, Any]) -> dict[str, Any]:
    return {
        'packet_type': evaluation.get('packet_type'),
        'status': evaluation.get('status'),
        'candidate_id': evaluation.get('candidate_id') or (evaluation.get('manifest') or {}).get('candidate_id'),
        'family': evaluation.get('family') or (evaluation.get('manifest') or {}).get('family'),
        'score': evaluation.get('score'),
        'source_autoresearch_artifact': evaluation.get('source_autoresearch_artifact'),
        'rejection_reasons': list(evaluation.get('rejection_reasons') or []),
        'requires_holdout': bool(evaluation.get('requires_holdout')),
        'shadow_admissible': False,
        'discovery_window': evaluation.get('discovery_window'),
    }


def _ineligible_holdout_packet(discovery_evaluation: dict[str, Any], reason: str, window_plan: dict[str, Any] | None = None) -> dict[str, Any]:
    manifest = validate_research_manifest(discovery_evaluation['manifest'])
    effective_window_plan = window_plan or build_discovery_holdout_window_plan()
    payload = {
        'packet_type': 'fast_desk_holdout_validation',
        'status': HOLDOUT_INELIGIBLE_STATUS,
        'evaluation_stage': 'holdout',
        'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
        'candidate_id': manifest['candidate_id'],
        'family': manifest['family'],
        'manifest': manifest,
        'discovery_evaluation_summary': _discovery_evaluation_summary(discovery_evaluation),
        'window_plan': effective_window_plan,
        'holdout_window': holdout_window_from_plan(effective_window_plan),
        'source_autoresearch_artifact': None,
        'candidate_summary': None,
        'score': None,
        'readiness_blockers': [],
        'rejection_reasons': [reason],
        'attribution': extract_candidate_attribution(None),
        'holdout_admissible': False,
        'shadow_admissible': False,
        'requires_holdout': False,
        'recommended_next_action': 'do_not_validate_blocked_discovery_candidate',
    }
    return _json_safe(payload)


def _holdout_output_rejection_reasons(
    top_candidates: list[dict[str, Any]],
    *,
    manifest: dict[str, Any],
    holdout_window: dict[str, Any],
) -> list[str]:
    if len(top_candidates) != 1:
        return ['holdout_candidate_count_not_one']
    candidate = top_candidates[0]
    reasons: list[str] = []
    if candidate.get('candidate_id') != manifest['candidate_id']:
        reasons.append('holdout_candidate_id_mismatch')
    if candidate.get('family') != manifest['family']:
        reasons.append('holdout_family_mismatch')
    candidate_window = {
        'stage': candidate.get('research_window_stage'),
        'interval': holdout_window.get('interval'),
        'period': holdout_window.get('period'),
        'bar_fraction_start': candidate.get('bar_window_start_fraction'),
        'bar_fraction_end': candidate.get('bar_window_end_fraction'),
    }
    if not _window_matches(candidate_window, holdout_window):
        reasons.append('holdout_window_mismatch')
    return reasons


def validate_research_manifest_holdout(
    discovery_evaluation: dict[str, Any],
    *,
    config_path: str,
    artifact_root: str | Path,
    json_out: str | Path | None = None,
    interval: str = '1h',
    period: str = '60d',
    discovery_fraction: float = 0.67,
    run_autoresearch_func: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate one discovery-passed manifest on the holdout surface.

    This function is deliberately downstream-scarce: it never writes promotion
    packets, never mutates shadow/paper/live config, and only sets
    ``shadow_admissible`` after a clean holdout score.
    """
    manifest = validate_research_manifest(discovery_evaluation['manifest'])
    window_plan = build_discovery_holdout_window_plan(
        interval=interval,
        period=period,
        discovery_fraction=discovery_fraction,
    )
    discovery_window = discovery_window_from_plan(window_plan)
    holdout_window = holdout_window_from_plan(window_plan)
    if discovery_evaluation.get('status') != DISCOVERY_PASS_STATUS or not discovery_evaluation.get('requires_holdout'):
        payload = _ineligible_holdout_packet(
            discovery_evaluation,
            'discovery_did_not_pass_or_does_not_require_holdout',
            window_plan,
        )
        _write_json_if_requested(payload, json_out)
        return payload
    if not _window_matches(discovery_evaluation.get('discovery_window'), discovery_window):
        payload = _ineligible_holdout_packet(
            discovery_evaluation,
            'discovery_window_mismatch_or_missing',
            window_plan,
        )
        _write_json_if_requested(payload, json_out)
        return payload

    artifact_dir = Path(artifact_root) / manifest['candidate_id']
    artifact_dir.mkdir(parents=True, exist_ok=True)
    holdout_artifact = artifact_dir / 'holdout-autoresearch.json'
    search_space = apply_window_to_search_space(manifest_to_autoresearch_search_space(manifest), holdout_window)

    if run_autoresearch_func is None:
        from trading.intraday_autoresearch import run_autoresearch as run_autoresearch_func

    autoresearch_payload = run_autoresearch_func(
        config_path,
        str(holdout_artifact),
        symbols=manifest['universe'],
        interval=holdout_window['interval'],
        period=holdout_window['period'],
        search_space=search_space,
        packet_root=None,
        packet_limit=0,
    )
    top_candidates = list((autoresearch_payload or {}).get('top_candidates') or [])
    candidate_summary = top_candidates[0] if top_candidates else None
    score = score_discovery_candidate(candidate_summary, filters=manifest['filters'])
    attribution = extract_candidate_attribution(candidate_summary)
    output_rejection_reasons = _holdout_output_rejection_reasons(
        top_candidates,
        manifest=manifest,
        holdout_window=holdout_window,
    )
    rejection_reasons = output_rejection_reasons + [
        reason for reason in score['rejection_reasons'] if reason not in output_rejection_reasons
    ]
    passed = score['status'] == DISCOVERY_PASS_STATUS and not output_rejection_reasons
    payload = {
        'packet_type': 'fast_desk_holdout_validation',
        'status': HOLDOUT_PASS_STATUS if passed else HOLDOUT_FAIL_STATUS,
        'evaluation_stage': 'holdout',
        'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
        'candidate_id': manifest['candidate_id'],
        'family': manifest['family'],
        'manifest': manifest,
        'discovery_evaluation_summary': _discovery_evaluation_summary(discovery_evaluation),
        'window_plan': window_plan,
        'holdout_window': holdout_window,
        'holdout_window_evidence': ((autoresearch_payload or {}).get('search_space') or {}).get('bar_window'),
        'source_autoresearch_artifact': str(holdout_artifact),
        'candidate_summary': candidate_summary,
        'score': score['score'],
        'readiness_blockers': score['readiness_blockers'],
        'rejection_reasons': rejection_reasons,
        'attribution': attribution,
        'holdout_admissible': passed,
        'shadow_admissible': False,
        'requires_holdout': False,
        'recommended_next_action': 'run_plateau_selection_before_packet_builder' if passed else 'reject_or_revise_manifest_before_shadow',
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


def validate_manifest_slate_holdout(
    discovery_slate: dict[str, Any],
    *,
    config_path: str,
    artifact_root: str | Path,
    json_out: str | Path | None = None,
    interval: str = '1h',
    period: str = '60d',
    discovery_fraction: float = 0.67,
    run_autoresearch_func: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    validations = [
        validate_research_manifest_holdout(
            evaluation,
            config_path=config_path,
            artifact_root=artifact_root,
            interval=interval,
            period=period,
            discovery_fraction=discovery_fraction,
            run_autoresearch_func=run_autoresearch_func,
        )
        for evaluation in discovery_slate.get('evaluations') or []
    ]
    passed_count = sum(1 for item in validations if item['status'] == HOLDOUT_PASS_STATUS)
    failed_count = sum(1 for item in validations if item['status'] == HOLDOUT_FAIL_STATUS)
    ineligible_count = sum(1 for item in validations if item['status'] == HOLDOUT_INELIGIBLE_STATUS)
    eligible_count = len(validations) - ineligible_count
    if passed_count:
        recommended_next_action = 'run_plateau_selection_before_packet_builder'
    elif failed_count:
        recommended_next_action = 'reject_or_revise_failed_holdout_candidates'
    else:
        recommended_next_action = 'no_holdout_candidates_from_discovery'
    payload = {
        'packet_type': 'fast_desk_holdout_validation_slate',
        'status': 'ready' if validations else 'empty',
        'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
        'source_discovery_packet_type': discovery_slate.get('packet_type'),
        'source_discovery_status': discovery_slate.get('status'),
        'evaluation_count': len(validations),
        'eligible_count': eligible_count,
        'passed_count': passed_count,
        'failed_count': failed_count,
        'ineligible_count': ineligible_count,
        'holdout_admissible_count': passed_count,
        'shadow_admissible_count': 0,
        'validations': validations,
        'recommended_next_action': recommended_next_action,
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


__all__ = [
    'DISCOVERY_PASS_STATUS',
    'HOLDOUT_FAIL_STATUS',
    'HOLDOUT_INELIGIBLE_STATUS',
    'HOLDOUT_PASS_STATUS',
    'HOLDOUT_PROMOTION_BOUNDARY',
    'validate_manifest_slate_holdout',
    'validate_research_manifest_holdout',
]
