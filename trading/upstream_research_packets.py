from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from trading.upstream_research_plateaus import PLATEAU_PROMOTION_BOUNDARY
from trading.upstream_research_validation import HOLDOUT_PASS_STATUS, HOLDOUT_PROMOTION_BOUNDARY

UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION = 'fast_desk_upstream_research_packet_v1'
UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY = 'upstream_research_packet_requires_controller_shadow_admission'
UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY = 'upstream_research_packets_require_controller_before_shadow'
_SAFE_PACKET_CANDIDATE_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{2,127}$')


def _json_safe(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload, allow_nan=False))


def _write_json(payload: dict[str, Any], path: str | Path) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + '\n', encoding='utf-8')


def _write_json_if_requested(payload: dict[str, Any], json_out: str | Path | None) -> None:
    if json_out:
        _write_json(payload, json_out)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _add_reason(reasons: list[str], reason: str) -> None:
    if reason not in reasons:
        reasons.append(reason)


def _shadow_admissible_present_not_false(surface: dict[str, Any]) -> bool:
    return 'shadow_admissible' in surface and surface.get('shadow_admissible') is not False


_FORBIDDEN_AUTHORITY_KEYS = {
    'shadow_admissible',
    'live_authority',
    'live_order_authority',
    'order_authority',
    'order_instruction',
    'order_instructions',
    'order_urgency',
    'execution_authority',
    'python_code',
    'source_code',
    'executable_code',
    'code',
    'callable',
    'entrypoint',
    'python_module',
    'import_path',
    'runtime_config_path',
    'config_path',
    'candidate_config_path',
    'state_db_path',
    'shadow_registry_path',
    'paper_config_path',
    'live_config_path',
}


_NORMALIZED_FORBIDDEN_AUTHORITY_KEYS = {re.sub(r'[^a-z0-9]+', '', key.lower()) for key in _FORBIDDEN_AUTHORITY_KEYS}


def _normalized_key(key: Any) -> str:
    return re.sub(r'[^a-z0-9]+', '', str(key).lower())


def _contains_forbidden_authority_key(value: Any, _seen: set[int] | None = None) -> bool:
    if _seen is None:
        _seen = set()
    if isinstance(value, dict):
        object_id = id(value)
        if object_id in _seen:
            return True
        _seen.add(object_id)
        for raw_key, nested_value in value.items():
            normalized_key = _normalized_key(raw_key)
            if normalized_key == 'shadowadmissible':
                if nested_value is not False:
                    return True
                continue
            if (
                normalized_key in _NORMALIZED_FORBIDDEN_AUTHORITY_KEYS
                or normalized_key.startswith('live')
                or any(
                    fragment in normalized_key
                    for fragment in (
                        'authority',
                        'order',
                        'urgency',
                        'position',
                        'positionsize',
                        'quantity',
                        'qty',
                        'units',
                        'shares',
                        'contracts',
                        'allocation',
                        'capital',
                        'leverage',
                        'riskbudget',
                        'weight',
                        'sizing',
                        'notional',
                        'execution',
                        'broker',
                        'trading',
                        'submit',
                        'route',
                        'exchange',
                        'account',
                        'amount',
                        'budget',
                        'dollar',
                        'cash',
                        'funds',
                        'golive',
                        'execute',
                        'placetrade',
                        'targetsize',
                        'sizeusd',
                        'alloc',
                    )
                )
                or ('exposure' in normalized_key and normalized_key != 'expectedregimeexposure')
            ):
                return True
            if _contains_forbidden_authority_key(nested_value, _seen):
                return True
        _seen.remove(object_id)
    elif isinstance(value, list):
        object_id = id(value)
        if object_id in _seen:
            return True
        _seen.add(object_id)
        found = any(_contains_forbidden_authority_key(item, _seen) for item in value)
        _seen.remove(object_id)
        return found
    return False


def _is_json_serializable(value: Any) -> bool:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        return False
    return True


def _json_safe_value(value: Any) -> Any:
    return value if _is_json_serializable(value) else '[non_json_serializable]'


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _safe_selected_candidate_ids_for_reporting(raw_selected: Any) -> list[str]:
    if not isinstance(raw_selected, list):
        return []
    if not all(isinstance(item, str) for item in raw_selected):
        return []
    return list(raw_selected)


def _source_field(payload: Any, field_name: str) -> Any:
    value = payload.get(field_name) if isinstance(payload, dict) else None
    if _contains_forbidden_authority_key(value):
        return '[redacted_forbidden_authority_field]'
    return _json_safe_value(value)


def _invalid_packet_slate(
    *,
    status: str,
    rejection_reason: str,
    holdout_slate: dict[str, Any],
    plateau_selection: dict[str, Any],
    json_out: str | Path | None,
) -> dict[str, Any]:
    payload = {
        'packet_type': 'fast_desk_upstream_research_packet_slate',
        'packet_schema_version': UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION,
        'status': status,
        'promotion_boundary': UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY,
        'source_holdout_packet_type': _source_field(holdout_slate, 'packet_type'),
        'source_holdout_status': _source_field(holdout_slate, 'status'),
        'source_plateau_packet_type': _source_field(plateau_selection, 'packet_type'),
        'source_plateau_status': _source_field(plateau_selection, 'status'),
        'selected_candidate_ids': _safe_selected_candidate_ids_for_reporting(_source_field(plateau_selection, 'selected_candidate_ids')),
        'built_candidate_ids': [],
        'rejected_candidate_ids': [],
        'packet_count': 0,
        'packet_paths': [],
        'shadow_admissible_count': 0,
        'candidate_results': [],
        'rejection_reasons': [rejection_reason],
        'recommended_next_action': 'reject_before_shadow_or_controller',
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


def _validate_holdout_slate_contract(holdout_slate: Any) -> str | None:
    if not isinstance(holdout_slate, dict):
        return 'invalid_holdout_slate_contract'
    if holdout_slate.get('packet_type') != 'fast_desk_holdout_validation_slate':
        return 'invalid_holdout_slate_contract'
    validations = holdout_slate.get('validations')
    status = holdout_slate.get('status')
    if not isinstance(status, str) or status not in {'ready', 'empty'}:
        return 'invalid_holdout_slate_contract'
    if holdout_slate.get('promotion_boundary') != HOLDOUT_PROMOTION_BOUNDARY:
        return 'invalid_holdout_slate_contract'
    if not isinstance(validations, list) or any(not isinstance(item, dict) for item in validations):
        return 'invalid_holdout_slate_contract'
    if holdout_slate.get('status') == 'empty' and validations:
        return 'invalid_holdout_slate_contract'
    candidate_ids = [str(item.get('candidate_id') or '').strip() for item in validations if item.get('candidate_id')]
    if len(candidate_ids) != len(set(candidate_ids)):
        return 'duplicate_holdout_candidate_ids'
    return None


def _validate_plateau_selection_contract(plateau_selection: Any) -> str | None:
    if not isinstance(plateau_selection, dict):
        return 'invalid_plateau_selection_contract'
    if plateau_selection.get('packet_type') != 'fast_desk_plateau_selection':
        return 'invalid_plateau_selection_contract'
    selected_candidate_ids = plateau_selection.get('selected_candidate_ids')
    rankings = plateau_selection.get('rankings')
    status = plateau_selection.get('status')
    if not isinstance(status, str) or status not in {'ready', 'empty'}:
        return 'invalid_plateau_selection_contract'
    if plateau_selection.get('promotion_boundary') != PLATEAU_PROMOTION_BOUNDARY:
        return 'invalid_plateau_selection_contract'
    if not isinstance(selected_candidate_ids, list) or any(not isinstance(item, str) for item in selected_candidate_ids):
        return 'invalid_plateau_selection_contract'
    if not isinstance(rankings, list) or any(not isinstance(item, dict) for item in rankings):
        return 'invalid_plateau_selection_contract'
    if plateau_selection.get('status') == 'empty' and (selected_candidate_ids or rankings):
        return 'invalid_plateau_selection_contract'
    if len(selected_candidate_ids) != len(set(selected_candidate_ids)):
        return 'duplicate_selected_candidate_ids'
    ranking_ids = [str(item.get('candidate_id') or '').strip() for item in rankings if item.get('candidate_id')]
    if len(ranking_ids) != len(set(ranking_ids)):
        return 'duplicate_plateau_candidate_ids'
    return None


def _index_by_candidate_id(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for item in items:
        candidate_id = str(item.get('candidate_id') or '').strip()
        if candidate_id:
            indexed[candidate_id] = item
    return indexed


def _candidate_packet_path(root: Path, candidate_id: str) -> tuple[Path | None, str | None]:
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        return None, 'packet_root_symlink_not_allowed'
    root_resolved = root.resolve()
    packet_path = root / f'{candidate_id}.json'
    if packet_path.is_symlink():
        return None, 'packet_path_symlink_not_allowed'
    if packet_path.parent.resolve() != root_resolved:
        return None, 'packet_path_outside_root'
    return packet_path, None


def _candidate_rejection_reasons(
    candidate_id: str,
    *,
    validation: dict[str, Any] | None,
    plateau_row: dict[str, Any] | None,
) -> list[str]:
    reasons: list[str] = []
    if not _SAFE_PACKET_CANDIDATE_ID_RE.fullmatch(candidate_id):
        return ['selected_candidate_id_unsafe_for_packet_path']
    if validation is None:
        reasons.append('selected_candidate_missing_from_holdout_validations')
    if plateau_row is None:
        reasons.append('selected_candidate_missing_from_plateau_rankings')
    if plateau_row is not None and plateau_row.get('plateau_admissible') is not True:
        reasons.append('selected_candidate_not_plateau_admissible')
    if validation is None:
        return reasons

    raw_manifest = validation.get('manifest')
    raw_summary = validation.get('candidate_summary')
    raw_discovery = validation.get('discovery_evaluation_summary')
    manifest = _as_dict(raw_manifest)
    summary = _as_dict(raw_summary)
    discovery = _as_dict(raw_discovery)
    if not isinstance(raw_manifest, dict):
        _add_reason(reasons, 'selected_candidate_manifest_malformed')
    if not isinstance(raw_summary, dict):
        _add_reason(reasons, 'selected_candidate_summary_malformed')
    if not isinstance(raw_discovery, dict):
        _add_reason(reasons, 'selected_candidate_discovery_summary_malformed')
    for manifest_key in ('session_policy', 'entry_template', 'exit_template', 'risk_envelope', 'generation_source'):
        if manifest_key in manifest and not isinstance(manifest.get(manifest_key), dict):
            _add_reason(reasons, 'selected_candidate_manifest_malformed')
    for template_key in ('entry_template', 'exit_template'):
        template = _as_dict(manifest.get(template_key))
        if 'parameters' in template and not isinstance(template.get('parameters'), dict):
            _add_reason(reasons, 'selected_candidate_manifest_malformed')
    for summary_key in ('baseline_summary', 'stress_summary'):
        if summary_key in summary and not isinstance(summary.get(summary_key), dict):
            _add_reason(reasons, 'selected_candidate_summary_malformed')
    if 'discovery_window' in discovery and not isinstance(discovery.get('discovery_window'), dict):
        _add_reason(reasons, 'selected_candidate_discovery_summary_malformed')
    if 'rejection_reasons' in discovery and not isinstance(discovery.get('rejection_reasons'), list):
        _add_reason(reasons, 'selected_candidate_discovery_summary_malformed')
    if 'source_autoresearch_artifact' in discovery and not isinstance(discovery.get('source_autoresearch_artifact'), str):
        _add_reason(reasons, 'selected_candidate_discovery_summary_malformed')
    if 'holdout_window' in validation and not isinstance(validation.get('holdout_window'), dict):
        _add_reason(reasons, 'selected_candidate_holdout_window_malformed')
    if 'source_autoresearch_artifact' in validation and not isinstance(validation.get('source_autoresearch_artifact'), str):
        _add_reason(reasons, 'selected_candidate_source_artifact_malformed')
    if 'parent_candidate_ids' in manifest and not _is_string_list(manifest.get('parent_candidate_ids')):
        _add_reason(reasons, 'selected_candidate_parent_ids_malformed')
    if 'readiness_blockers' in validation and not _is_string_list(validation.get('readiness_blockers')):
        _add_reason(reasons, 'selected_candidate_readiness_blockers_malformed')
    if 'readiness_blockers' in summary and not _is_string_list(summary.get('readiness_blockers')):
        _add_reason(reasons, 'selected_candidate_summary_malformed')
    if 'rejection_reasons' in validation and not _is_string_list(validation.get('rejection_reasons')):
        _add_reason(reasons, 'selected_candidate_rejection_reasons_malformed')
    if plateau_row is not None:
        for plateau_list_key in ('neighbor_candidate_ids', 'passing_neighbor_candidate_ids', 'failed_neighbor_candidate_ids'):
            if plateau_list_key in plateau_row and not _is_string_list(plateau_row.get(plateau_list_key)):
                _add_reason(reasons, 'selected_candidate_plateau_neighbors_malformed')
        if 'rejection_reasons' in plateau_row and not _is_string_list(plateau_row.get('rejection_reasons')):
            _add_reason(reasons, 'selected_candidate_plateau_rejection_reasons_malformed')
    for summary_root in (summary, _as_dict(summary.get('baseline_summary')), _as_dict(summary.get('stress_summary'))):
        for mapping_key in ('per_asset_avg_return_pct', 'per_asset_trade_count', 'session_trade_counts', 'regime_counts'):
            if mapping_key in summary_root and not isinstance(summary_root.get(mapping_key), dict):
                _add_reason(reasons, 'selected_candidate_summary_malformed')
    if _contains_forbidden_authority_key(
        {
            'manifest': _manifest_authority_scan_projection(manifest),
            'validation': _validation_authority_scan_projection(validation),
            'candidate_summary': summary,
            'discovery_evaluation_summary': discovery,
            'holdout_window': _as_dict(validation.get('holdout_window')),
            'source_autoresearch_artifact': validation.get('source_autoresearch_artifact'),
            'plateau_row': plateau_row or {},
        }
    ):
        _add_reason(reasons, 'selected_candidate_contains_forbidden_authority_field')
    if not _is_json_serializable({'validation': validation, 'plateau_row': plateau_row}):
        _add_reason(reasons, 'selected_candidate_not_json_serializable')

    validation_family = str(validation.get('family') or '').strip()
    manifest_family = str(manifest.get('family') or '').strip()
    summary_family = str(summary.get('family') or '').strip() if summary else ''
    discovery_family = str(discovery.get('family') or '').strip() if discovery else ''
    plateau_family = str((plateau_row or {}).get('family') or '').strip()
    if not validation_family or not manifest_family or not summary_family or not plateau_family:
        reasons.append('selected_candidate_family_missing')
    elif len({validation_family, manifest_family, summary_family, plateau_family}) != 1:
        reasons.append('selected_candidate_family_mismatch')
    if not discovery_family:
        reasons.append('selected_candidate_discovery_family_missing')
    elif validation_family and discovery_family != validation_family:
        reasons.append('selected_candidate_discovery_family_mismatch')

    if validation.get('packet_type') != 'fast_desk_holdout_validation':
        reasons.append('invalid_holdout_validation_packet_type')
    if validation.get('status') != HOLDOUT_PASS_STATUS:
        reasons.append('selected_candidate_holdout_not_passed')
    if validation.get('evaluation_stage') != 'holdout':
        reasons.append('selected_candidate_not_holdout_stage')
    if validation.get('promotion_boundary') != HOLDOUT_PROMOTION_BOUNDARY:
        reasons.append('selected_candidate_holdout_boundary_mismatch')
    if validation.get('holdout_admissible') is not True:
        reasons.append('selected_candidate_not_holdout_admissible')
    if validation.get('rejection_reasons'):
        reasons.append('selected_candidate_has_holdout_rejections')
    if _shadow_admissible_present_not_false(validation):
        reasons.append('selected_candidate_holdout_attempted_shadow_admission')
    if plateau_row is not None and _shadow_admissible_present_not_false(plateau_row):
        reasons.append('selected_candidate_plateau_attempted_shadow_admission')
    if _shadow_admissible_present_not_false(discovery):
        reasons.append('selected_candidate_discovery_attempted_shadow_admission')
    if validation.get('candidate_id') != candidate_id:
        reasons.append('selected_candidate_holdout_id_mismatch')
    if manifest.get('candidate_id') != candidate_id:
        reasons.append('selected_candidate_manifest_id_mismatch')
    if summary and summary.get('candidate_id') != candidate_id:
        reasons.append('selected_candidate_summary_id_mismatch')
    if discovery and discovery.get('candidate_id') != candidate_id:
        reasons.append('selected_candidate_discovery_id_mismatch')
    if plateau_row is not None and plateau_row.get('candidate_id') != candidate_id:
        reasons.append('selected_candidate_plateau_id_mismatch')
    return reasons


def _frozen_parameters(validation: dict[str, Any]) -> dict[str, Any]:
    manifest = _as_dict(validation.get('manifest'))
    session = _as_dict(manifest.get('session_policy'))
    entry_template = _as_dict(manifest.get('entry_template'))
    exit_template = _as_dict(manifest.get('exit_template'))
    entry = _as_dict(entry_template.get('parameters'))
    exit_params = _as_dict(exit_template.get('parameters'))
    frozen = {
        'candidate_id': validation.get('candidate_id') or manifest.get('candidate_id'),
        'family': validation.get('family') or manifest.get('family'),
        'session_window_name': session.get('name'),
        'session_start_hour_utc': session.get('start_hour_utc'),
        'session_end_hour_utc': session.get('end_hour_utc'),
        'compression_threshold_pct': entry.get('compression_threshold_pct'),
        'breakout_buffer_pct': entry.get('breakout_buffer_pct'),
        'stop_loss_pct': exit_params.get('stop_loss_pct'),
        'take_profit_pct': exit_params.get('take_profit_pct'),
        'max_holding_bars': exit_params.get('max_holding_bars'),
        'bar_interval': (_as_dict(validation.get('holdout_window')).get('interval') or '1h'),
        'lookback_bars': entry.get('lookback_bars', 24),
        'breakout_lookback_bars': entry.get('breakout_lookback_bars'),
        'compression_lookback_bars': entry.get('compression_lookback_bars'),
        'trend_lookback_bars': entry.get('trend_lookback_bars'),
        'exit_on_trend_break': exit_params.get('exit_on_trend_break'),
    }
    for optional_key in ('activity_ratio_threshold', 'retest_tolerance_pct', 'peer_confirmation_min_count', 'peer_breakout_tolerance_pct'):
        if optional_key in entry:
            frozen[optional_key] = entry[optional_key]
    return {key: value for key, value in frozen.items() if value is not None}


def _expected_shadow_behavior(validation: dict[str, Any]) -> dict[str, Any]:
    summary = _as_dict(validation.get('candidate_summary'))
    baseline = _as_dict(summary.get('baseline_summary')) or summary
    stress = _as_dict(summary.get('stress_summary'))
    return {
        'expected_trade_frequency': {
            'holdout_total_trades': baseline.get('total_trades') or summary.get('total_trades'),
            'stress_total_trades': stress.get('total_trades'),
        },
        'expected_symbol_contribution': {
            'per_asset_avg_return_pct': dict(baseline.get('per_asset_avg_return_pct') or {}),
            'per_asset_trade_count': dict(baseline.get('per_asset_trade_count') or {}),
        },
        'expected_session_distribution': {
            'session_trade_counts': dict(baseline.get('session_trade_counts') or {}),
            'session_concentration': baseline.get('session_concentration'),
        },
        'expected_regime_exposure': {
            'regime_counts': dict(baseline.get('regime_counts') or {}),
            'dominant_regime_share': baseline.get('dominant_regime_share'),
        },
        'expected_exit_profile': {
            'status': 'exit_mix_not_available_in_research_replay',
        },
    }


def _discovery_window_summary(validation: dict[str, Any]) -> dict[str, Any]:
    discovery = _as_dict(validation.get('discovery_evaluation_summary'))
    return {
        'packet_type': discovery.get('packet_type'),
        'status': discovery.get('status'),
        'score': discovery.get('score'),
        'source_autoresearch_artifact': discovery.get('source_autoresearch_artifact'),
        'rejection_reasons': list(discovery.get('rejection_reasons') or []),
        'requires_holdout': bool(discovery.get('requires_holdout')),
        'shadow_admissible': False,
        'window': discovery.get('discovery_window'),
    }


def _holdout_window_summary(validation: dict[str, Any]) -> dict[str, Any]:
    return {
        'packet_type': validation.get('packet_type'),
        'status': validation.get('status'),
        'score': validation.get('score'),
        'source_autoresearch_artifact': validation.get('source_autoresearch_artifact'),
        'rejection_reasons': list(validation.get('rejection_reasons') or []),
        'holdout_admissible': bool(validation.get('holdout_admissible')),
        'shadow_admissible': False,
        'window': validation.get('holdout_window'),
    }


def _stability_summary(plateau_row: dict[str, Any]) -> dict[str, Any]:
    return {
        'plateau_status': plateau_row.get('plateau_status'),
        'plateau_score': plateau_row.get('plateau_score'),
        'holdout_score': plateau_row.get('holdout_score'),
        'stability_summary': plateau_row.get('stability_summary') or {},
        'sensitivity_summary': plateau_row.get('sensitivity_summary') or {},
        'discovery_holdout_summary': plateau_row.get('discovery_holdout_summary') or {},
        'cross_symbol_summary': plateau_row.get('cross_symbol_summary') or {},
    }


def _operator_safe_summary_line(validation: dict[str, Any], plateau_row: dict[str, Any]) -> str:
    candidate_id = validation.get('candidate_id')
    family = validation.get('family')
    plateau_status = plateau_row.get('plateau_status')
    holdout_score = validation.get('score')
    return f'{candidate_id} ({family}) built as research-only packet; holdout_score={holdout_score}; plateau_status={plateau_status}; controller review required before shadow.'


_PACKET_MANIFEST_FIELDS = (
    'manifest_version',
    'promotion_boundary',
    'candidate_id',
    'family',
    'universe',
    'session_policy',
    'entry_template',
    'exit_template',
    'filters',
    'regime_target',
    'generation_source',
    'parent_candidate_ids',
    'expected_edge_statement',
    'invalidation_rule',
    'metadata',
)


def _packet_manifest_projection(manifest: dict[str, Any]) -> dict[str, Any]:
    return {key: manifest[key] for key in _PACKET_MANIFEST_FIELDS if key in manifest}


_CANDIDATE_SUMMARY_FIELDS = (
    'candidate_id',
    'family',
    'score',
    'avg_net_return_pct',
    'stress_avg_net_return_pct',
    'total_trades',
    'readiness_blockers',
)
_SUMMARY_SECTION_FIELDS = (
    'avg_net_return_pct',
    'total_trades',
    'per_asset_avg_return_pct',
    'per_asset_trade_count',
    'session_trade_counts',
    'regime_counts',
    'session_concentration',
    'dominant_regime_share',
)


def _summary_section_projection(summary_section: dict[str, Any]) -> dict[str, Any]:
    return {key: summary_section[key] for key in _SUMMARY_SECTION_FIELDS if key in summary_section}


def _candidate_summary_projection(candidate_summary: dict[str, Any]) -> dict[str, Any]:
    projected = {key: candidate_summary[key] for key in _CANDIDATE_SUMMARY_FIELDS if key in candidate_summary}
    for section_key in ('baseline_summary', 'stress_summary'):
        section = _as_dict(candidate_summary.get(section_key))
        if section:
            projected[section_key] = _summary_section_projection(section)
    return projected


def _manifest_authority_scan_projection(manifest: dict[str, Any]) -> dict[str, Any]:
    projected = dict(manifest)
    risk_envelope = projected.get('risk_envelope')
    if isinstance(risk_envelope, dict):
        projected['risk_envelope'] = {
            key: value
            for key, value in risk_envelope.items()
            if key not in {'max_notional_usd', 'max_open_positions', 'execution_profile'}
        }
    return projected


def _validation_authority_scan_projection(validation: dict[str, Any]) -> dict[str, Any]:
    projected = dict(validation)
    projected['manifest'] = _manifest_authority_scan_projection(_as_dict(validation.get('manifest')))
    return projected


def _build_packet(validation: dict[str, Any], plateau_row: dict[str, Any]) -> dict[str, Any]:
    manifest = _as_dict(validation.get('manifest'))
    candidate_summary = _as_dict(validation.get('candidate_summary'))
    packet_manifest = _packet_manifest_projection(manifest)
    packet = {
        'packet_type': 'fast_desk_upstream_research_packet',
        'packet_schema_version': UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION,
        'status': 'research_packet_built_requires_controller',
        'candidate_id': validation.get('candidate_id'),
        'family': validation.get('family'),
        'packet_role': 'research_only_exact_candidate_packet',
        'promotion_boundary': UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY,
        'shadow_admissible': False,
        'manifest': packet_manifest,
        'parent_candidate_ids': list(manifest.get('parent_candidate_ids') or []),
        'generation_source': manifest.get('generation_source') or {},
        'theory_statement': manifest.get('expected_edge_statement'),
        'invalidation_rule': manifest.get('invalidation_rule'),
        'frozen_parameters': _frozen_parameters(validation),
        'discovery_window_summary': _discovery_window_summary(validation),
        'holdout_window_summary': _holdout_window_summary(validation),
        'stability_summary': _stability_summary(plateau_row),
        'neighbor_candidate_ids': list(plateau_row.get('neighbor_candidate_ids') or []),
        'expected_shadow_behavior': _expected_shadow_behavior(validation),
        'source_artifacts': {
            'discovery_autoresearch': _as_dict(validation.get('discovery_evaluation_summary')).get('source_autoresearch_artifact'),
            'holdout_autoresearch': validation.get('source_autoresearch_artifact'),
            'plateau_selection': None,
        },
        'candidate_summary': _candidate_summary_projection(candidate_summary),
        'readiness_blockers': list(validation.get('readiness_blockers') or candidate_summary.get('readiness_blockers') or []),
        'rejection_reasons': [],
        'operator_safe_summary_line': _operator_safe_summary_line(validation, plateau_row),
        'recommended_next_action': 'review_research_packet_then_controller_decides_shadow_admission',
    }
    return _json_safe(packet)


def build_upstream_research_packets(
    holdout_slate: dict[str, Any],
    plateau_selection: dict[str, Any],
    *,
    packet_root: str | Path | None = None,
    json_out: str | Path | None = None,
) -> dict[str, Any]:
    holdout_rejection = _validate_holdout_slate_contract(holdout_slate)
    if holdout_rejection:
        return _invalid_packet_slate(
            status='invalid_holdout_slate',
            rejection_reason=holdout_rejection,
            holdout_slate=holdout_slate,
            plateau_selection=plateau_selection,
            json_out=json_out,
        )
    plateau_rejection = _validate_plateau_selection_contract(plateau_selection)
    if plateau_rejection:
        return _invalid_packet_slate(
            status='invalid_plateau_selection',
            rejection_reason=plateau_rejection,
            holdout_slate=holdout_slate,
            plateau_selection=plateau_selection,
            json_out=json_out,
        )
    if packet_root is None:
        return _invalid_packet_slate(
            status='invalid_packet_root',
            rejection_reason='packet_root_required_for_artifact_emission',
            holdout_slate=holdout_slate,
            plateau_selection=plateau_selection,
            json_out=json_out,
        )

    selected_candidate_ids = [str(candidate_id) for candidate_id in plateau_selection.get('selected_candidate_ids') or []]
    validations = _index_by_candidate_id(list(holdout_slate.get('validations') or []))
    plateau_rows = _index_by_candidate_id(list(plateau_selection.get('rankings') or []))
    packet_paths: list[str] = []
    built_candidate_ids: list[str] = []
    rejected_candidate_ids: list[str] = []
    candidate_results: list[dict[str, Any]] = []
    root = Path(packet_root) if packet_root is not None else None

    for candidate_id in selected_candidate_ids:
        validation = validations.get(candidate_id)
        plateau_row = plateau_rows.get(candidate_id)
        rejection_reasons = _candidate_rejection_reasons(candidate_id, validation=validation, plateau_row=plateau_row)
        if rejection_reasons:
            rejected_candidate_ids.append(candidate_id)
            candidate_results.append(
                {
                    'candidate_id': candidate_id,
                    'status': 'rejected',
                    'rejection_reasons': rejection_reasons,
                    'packet_path': None,
                }
            )
            continue
        assert validation is not None
        assert plateau_row is not None
        packet = _build_packet(validation, plateau_row)
        if _contains_forbidden_authority_key(packet):
            rejected_candidate_ids.append(candidate_id)
            candidate_results.append(
                {
                    'candidate_id': candidate_id,
                    'status': 'rejected',
                    'rejection_reasons': ['built_packet_contains_forbidden_authority_field'],
                    'packet_path': None,
                }
            )
            continue
        packet_path = None
        if root is not None:
            packet_path, packet_path_rejection = _candidate_packet_path(root, candidate_id)
            if packet_path_rejection:
                rejected_candidate_ids.append(candidate_id)
                candidate_results.append(
                    {
                        'candidate_id': candidate_id,
                        'status': 'rejected',
                        'rejection_reasons': [packet_path_rejection],
                        'packet_path': None,
                    }
                )
                continue
            assert packet_path is not None
            _write_json(packet, packet_path)
            packet_paths.append(str(packet_path))
        built_candidate_ids.append(candidate_id)
        candidate_results.append(
            {
                'candidate_id': candidate_id,
                'status': 'packet_built',
                'rejection_reasons': [],
                'packet_path': str(packet_path) if packet_path else None,
            }
        )

    if built_candidate_ids and rejected_candidate_ids:
        status = 'degraded'
        recommended_next_action = 'review_built_packets_and_reject_failed_candidates_before_controller'
    elif built_candidate_ids:
        status = 'ready'
        recommended_next_action = 'review_research_packets_then_controller_decides_shadow_admission'
    elif selected_candidate_ids:
        status = 'blocked'
        recommended_next_action = 'reject_selected_candidates_before_packet_builder'
    else:
        status = 'empty'
        recommended_next_action = 'no_selected_plateaus_for_packet_builder'

    payload = {
        'packet_type': 'fast_desk_upstream_research_packet_slate',
        'packet_schema_version': UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION,
        'status': status,
        'promotion_boundary': UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY,
        'source_holdout_packet_type': holdout_slate.get('packet_type'),
        'source_holdout_status': holdout_slate.get('status'),
        'source_plateau_packet_type': plateau_selection.get('packet_type'),
        'source_plateau_status': plateau_selection.get('status'),
        'selected_candidate_ids': selected_candidate_ids,
        'built_candidate_ids': built_candidate_ids,
        'rejected_candidate_ids': rejected_candidate_ids,
        'packet_count': len(built_candidate_ids),
        'packet_paths': packet_paths,
        'shadow_admissible_count': 0,
        'candidate_results': candidate_results,
        'rejection_reasons': [],
        'recommended_next_action': recommended_next_action,
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


__all__ = [
    'UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY',
    'UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION',
    'UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY',
    'build_upstream_research_packets',
]
