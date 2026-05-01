from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from trading.fast_desk_shadow import (
    FAMILY_TO_STRATEGY_NAME,
    REQUIRED_FROZEN_PARAMETER_FIELDS,
    REQUIRED_FROZEN_PARAMETER_FIELDS_BY_FAMILY,
    _shadow_admission_rejection_reason,
    _validate_packet,
)
from trading.upstream_research_packets import (
    UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY,
    UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION,
    UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY,
    _contains_forbidden_authority_key,
    _is_json_serializable,
)

UPSTREAM_RESEARCH_CONTROLLER_SCHEMA_VERSION = 'fast_desk_upstream_research_controller_v1'
CONTROLLER_SHADOW_ADMITTED_BOUNDARY = 'controller_shadow_admitted_exact_candidate_v1'
CONTROLLER_SLATE_PROMOTION_BOUNDARY = 'controller_admission_outputs_require_shadow_registry_registration'
MAX_SHADOW_ADMISSION_NOTIONAL_USD = 50.0
_SAFE_CONTROLLER_CANDIDATE_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{2,127}$')
_ALLOWED_APPROVAL_FIELDS = {
    'approval_type',
    'candidate_id',
    'decision',
    'operator_id',
    'reviewed_at',
    'review_reason',
    'shadow_position_size_notional_usd',
}
_REQUIRED_RESEARCH_FROZEN_FIELDS = set(REQUIRED_FROZEN_PARAMETER_FIELDS) - {'position_size_notional_usd'}


def _json_safe(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload, allow_nan=False))


def _write_json(payload: dict[str, Any], path: str | Path) -> None:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.is_symlink():
        raise ValueError('json_output_symlink_not_allowed')
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + '\n', encoding='utf-8')


def _write_json_if_requested(payload: dict[str, Any], json_out: str | Path | None) -> None:
    if json_out:
        _write_json(payload, json_out)


def _same_path(left: str | Path | None, right: str | Path | None) -> bool:
    if left is None or right is None:
        return False
    return Path(left).resolve(strict=False) == Path(right).resolve(strict=False)


def _json_out_path_rejection(
    json_out: str | Path | None,
    *,
    shadow_config_path: str | Path | None = None,
    source_packet_paths: list[str] | None = None,
    admitted_packet_paths: list[str | Path] | None = None,
    admitted_packet_root: str | Path | None = None,
) -> str | None:
    if json_out is None:
        return None
    out_path = Path(json_out)
    if out_path.is_symlink():
        return 'json_output_path_symlink_not_allowed'
    if _same_path(out_path, shadow_config_path):
        return 'json_output_path_matches_shadow_config_path'
    if admitted_packet_root is not None and _same_path(out_path.parent, admitted_packet_root):
        return 'json_output_path_matches_admitted_packet_path'
    for source_path in source_packet_paths or []:
        if _same_path(out_path, source_path):
            return 'json_output_path_matches_source_packet_path'
    for admitted_path in admitted_packet_paths or []:
        if _same_path(out_path, admitted_path):
            return 'json_output_path_matches_admitted_packet_path'
    return None


def _raw_string_leaves(value: Any) -> list[str]:
    leaves: list[str] = []
    seen: set[int] = set()

    def visit(item: Any) -> None:
        if isinstance(item, str) and item.strip():
            leaves.append(item.strip())
        elif isinstance(item, dict):
            object_id = id(item)
            if object_id in seen:
                return
            seen.add(object_id)
            for nested in item.values():
                visit(nested)
            seen.remove(object_id)
        elif isinstance(item, list | tuple):
            object_id = id(item)
            if object_id in seen:
                return
            seen.add(object_id)
            for nested in item:
                visit(nested)
            seen.remove(object_id)

    visit(value)
    return leaves


def _raw_source_packet_paths(packet_slate: Any) -> list[str]:
    paths: list[str] = []
    seen: set[int] = set()

    def harvest(value: Any) -> None:
        if isinstance(value, dict):
            object_id = id(value)
            if object_id in seen:
                return
            seen.add(object_id)
            for raw_key, nested in value.items():
                normalized_key = str(raw_key).strip().lower()
                if 'packet_path' in normalized_key:
                    paths.extend(_raw_string_leaves(nested))
                else:
                    harvest(nested)
            seen.remove(object_id)
        elif isinstance(value, list | tuple):
            object_id = id(value)
            if object_id in seen:
                return
            seen.add(object_id)
            for item in value:
                harvest(item)
            seen.remove(object_id)

    harvest(packet_slate)
    return list(dict.fromkeys(paths))


def _raw_built_candidate_ids(packet_slate: Any) -> list[str]:
    candidate_ids: list[str] = []
    seen: set[int] = set()

    def harvest(value: Any) -> None:
        if isinstance(value, dict):
            object_id = id(value)
            if object_id in seen:
                return
            seen.add(object_id)
            for raw_key, nested in value.items():
                normalized_key = str(raw_key).strip().lower()
                if normalized_key in {'candidate_id', 'candidate_ids', 'built_candidate_ids', 'selected_candidate_ids'}:
                    candidate_ids.extend(_raw_string_leaves(nested))
                else:
                    harvest(nested)
            seen.remove(object_id)
        elif isinstance(value, list | tuple):
            object_id = id(value)
            if object_id in seen:
                return
            seen.add(object_id)
            for item in value:
                harvest(item)
            seen.remove(object_id)

    harvest(packet_slate)
    return list(dict.fromkeys(candidate_ids))


def _raw_approval_candidate_ids(approvals: Any) -> list[str]:
    candidate_ids = []
    if isinstance(approvals, dict) and isinstance(approvals.get('candidate_id'), str) and approvals.get('candidate_id').strip():
        return [approvals['candidate_id'].strip()]
    if not isinstance(approvals, list):
        return []
    for approval in approvals:
        if isinstance(approval, dict) and isinstance(approval.get('candidate_id'), str) and approval.get('candidate_id').strip():
            candidate_ids.append(approval['candidate_id'].strip())
    return list(dict.fromkeys(candidate_ids))


def _prospective_admitted_packet_paths(packet_slate: Any, admitted_packet_root: str | Path | None, approvals: Any = None) -> list[Path]:
    if admitted_packet_root is None:
        return []
    root = Path(admitted_packet_root)
    candidate_ids = list(dict.fromkeys([*_raw_built_candidate_ids(packet_slate), *_raw_approval_candidate_ids(approvals)]))
    return [root / f'{candidate_id}.json' for candidate_id in candidate_ids]


def _validate_max_shadow_notional(max_shadow_notional_usd: float) -> tuple[float | None, str | None]:
    if isinstance(max_shadow_notional_usd, bool) or not isinstance(max_shadow_notional_usd, int | float):
        return None, 'max_shadow_notional_invalid'
    value = float(max_shadow_notional_usd)
    if not math.isfinite(value) or value <= 0:
        return None, 'max_shadow_notional_invalid'
    return min(value, MAX_SHADOW_ADMISSION_NOTIONAL_USD), None


def _read_json(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if path.is_symlink():
        return None, 'source_packet_symlink_not_allowed'
    if not path.exists():
        return None, 'source_packet_missing'
    if not path.is_file():
        return None, 'source_packet_not_file'
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError:
        return None, 'source_packet_invalid_json'
    if not isinstance(payload, dict):
        return None, 'source_packet_not_object'
    return payload, None


def _candidate_id_safe(candidate_id: str) -> bool:
    return bool(_SAFE_CONTROLLER_CANDIDATE_ID_RE.fullmatch(candidate_id))


def _valid_iso_datetime(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return False
    return True


def _candidate_packet_path(root: Path, candidate_id: str) -> tuple[Path | None, str | None]:
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        return None, 'admitted_packet_root_symlink_not_allowed'
    root_resolved = root.resolve()
    packet_path = root / f'{candidate_id}.json'
    if packet_path.is_symlink():
        return None, 'admitted_packet_path_symlink_not_allowed'
    if packet_path.parent.resolve() != root_resolved:
        return None, 'admitted_packet_path_outside_root'
    return packet_path, None


def _invalid_controller_slate(
    *,
    status: str,
    rejection_reason: str,
    packet_slate: Any,
    approvals: Any,
    json_out: str | Path | None,
) -> dict[str, Any]:
    approval_candidate_ids = []
    if isinstance(approvals, list):
        approval_candidate_ids = [item.get('candidate_id') for item in approvals if isinstance(item, dict) and isinstance(item.get('candidate_id'), str)]
    payload = {
        'packet_type': 'fast_desk_upstream_research_controller_slate',
        'packet_schema_version': UPSTREAM_RESEARCH_CONTROLLER_SCHEMA_VERSION,
        'status': status,
        'promotion_boundary': CONTROLLER_SLATE_PROMOTION_BOUNDARY,
        'source_packet_slate_type': packet_slate.get('packet_type') if isinstance(packet_slate, dict) else None,
        'source_packet_slate_status': packet_slate.get('status') if isinstance(packet_slate, dict) else None,
        'approval_candidate_ids': approval_candidate_ids,
        'admitted_candidate_ids': [],
        'rejected_candidate_ids': [],
        'skipped_candidate_ids': [],
        'shadow_admissible_count': 0,
        'admitted_packet_paths': [],
        'shadow_registry_entries': [],
        'candidate_results': [],
        'rejection_reasons': [rejection_reason],
        'recommended_next_action': 'reject_before_shadow_registry_registration',
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


def _validate_packet_slate_contract(packet_slate: Any) -> str | None:
    if not isinstance(packet_slate, dict):
        return 'invalid_packet_slate_contract'
    if packet_slate.get('packet_type') != 'fast_desk_upstream_research_packet_slate':
        return 'invalid_packet_slate_contract'
    if packet_slate.get('packet_schema_version') != UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION:
        return 'invalid_packet_slate_contract'
    if packet_slate.get('promotion_boundary') != UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY:
        return 'invalid_packet_slate_contract'
    status = packet_slate.get('status')
    if status not in {'ready', 'degraded', 'empty'}:
        return 'invalid_packet_slate_contract'
    for field_name in ('selected_candidate_ids', 'built_candidate_ids', 'rejected_candidate_ids', 'packet_paths'):
        value = packet_slate.get(field_name)
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            return 'invalid_packet_slate_contract'
    candidate_results = packet_slate.get('candidate_results')
    if not isinstance(candidate_results, list) or any(not isinstance(item, dict) for item in candidate_results):
        return 'invalid_packet_slate_contract'
    if packet_slate.get('shadow_admissible_count') not in (0, None):
        return 'packet_slate_already_shadow_admissible'
    built_candidate_ids = packet_slate.get('built_candidate_ids') or []
    if len(built_candidate_ids) != len(set(built_candidate_ids)):
        return 'duplicate_built_candidate_ids'
    if status == 'empty' and built_candidate_ids:
        return 'invalid_packet_slate_contract'
    return None


def _packet_path_by_candidate_id(packet_slate: dict[str, Any]) -> dict[str, str]:
    paths: dict[str, str] = {}
    for result in packet_slate.get('candidate_results') or []:
        if result.get('status') != 'packet_built':
            continue
        candidate_id = str(result.get('candidate_id') or '').strip()
        packet_path = str(result.get('packet_path') or '').strip()
        if candidate_id and packet_path:
            paths[candidate_id] = packet_path
    return paths


def _approval_rejection_reasons(approval: Any, *, max_shadow_notional_usd: float) -> list[str]:
    reasons: list[str] = []
    if not isinstance(approval, dict):
        return ['approval_contract_malformed']
    unknown_fields = sorted(set(approval) - _ALLOWED_APPROVAL_FIELDS)
    if unknown_fields:
        reasons.append('approval_contains_unknown_fields')
    if approval.get('approval_type') != 'fast_desk_shadow_admission_approval_v1':
        reasons.append('approval_type_invalid')
    if approval.get('decision') != 'approve_shadow':
        reasons.append('approval_decision_not_approve_shadow')
    candidate_id = str(approval.get('candidate_id') or '').strip()
    if not candidate_id or not _candidate_id_safe(candidate_id):
        reasons.append('approval_candidate_id_invalid')
    if not isinstance(approval.get('operator_id'), str) or not approval.get('operator_id', '').strip():
        reasons.append('approval_operator_id_required')
    if not _valid_iso_datetime(approval.get('reviewed_at')):
        reasons.append('approval_reviewed_at_invalid')
    if not isinstance(approval.get('review_reason'), str) or not approval.get('review_reason', '').strip():
        reasons.append('approval_review_reason_required')
    notional = approval.get('shadow_position_size_notional_usd')
    if isinstance(notional, bool) or not isinstance(notional, int | float):
        reasons.append('shadow_notional_required')
    else:
        notional_value = float(notional)
        if not math.isfinite(notional_value):
            reasons.append('shadow_notional_not_finite')
        elif notional_value <= 0:
            reasons.append('shadow_notional_must_be_positive')
        if math.isfinite(notional_value) and notional_value > max_shadow_notional_usd:
            reasons.append('shadow_notional_exceeds_controller_cap')
    return reasons


def _approval_index(approvals: Any) -> tuple[dict[str, dict[str, Any]], str | None]:
    if not isinstance(approvals, list):
        return {}, 'invalid_approval_contract'
    indexed: dict[str, dict[str, Any]] = {}
    for approval in approvals:
        if not isinstance(approval, dict):
            return {}, 'invalid_approval_contract'
        candidate_id = str(approval.get('candidate_id') or '').strip()
        if not candidate_id:
            return {}, 'invalid_approval_contract'
        if candidate_id in indexed:
            return {}, 'duplicate_approval_candidate_ids'
        indexed[candidate_id] = approval
    return indexed, None


def _validate_shadow_config_path(shadow_config_path: str | Path | None) -> str | None:
    if shadow_config_path is None:
        return 'shadow_config_path_required'
    path = Path(shadow_config_path)
    if not path.is_absolute():
        return 'shadow_config_path_must_be_absolute'
    if path.is_symlink():
        return 'shadow_config_path_symlink_not_allowed'
    if not path.exists():
        return 'shadow_config_path_missing'
    if not path.is_file():
        return 'shadow_config_path_not_file'
    return None


def _validate_admitted_packet_root(admitted_packet_root: str | Path | None) -> str | None:
    if admitted_packet_root is None:
        return 'admitted_packet_root_required'
    root = Path(admitted_packet_root)
    if root.is_symlink():
        return 'admitted_packet_root_symlink_not_allowed'
    if root.exists() and not root.is_dir():
        return 'admitted_packet_root_not_directory'
    return None


def _validate_source_research_packet(packet: dict[str, Any], *, candidate_id: str) -> list[str]:
    reasons: list[str] = []
    if packet.get('packet_type') != 'fast_desk_upstream_research_packet':
        reasons.append('source_packet_type_invalid')
    if packet.get('packet_schema_version') != UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION:
        reasons.append('source_packet_schema_invalid')
    if packet.get('status') != 'research_packet_built_requires_controller':
        reasons.append('source_packet_status_invalid')
    if packet.get('packet_role') != 'research_only_exact_candidate_packet':
        reasons.append('source_packet_role_invalid')
    if packet.get('promotion_boundary') != UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY or packet.get('shadow_admissible') is not False:
        reasons.append('source_packet_not_research_only')
    if packet.get('candidate_id') != candidate_id:
        reasons.append('source_packet_candidate_id_mismatch')
    family = str(packet.get('family') or '').strip().lower()
    if not family:
        reasons.append('source_packet_family_missing')
    elif family not in FAMILY_TO_STRATEGY_NAME:
        reasons.append('source_packet_runtime_family_unsupported')
    frozen = packet.get('frozen_parameters')
    if not isinstance(frozen, dict):
        reasons.append('source_packet_frozen_parameters_malformed')
        return reasons
    if frozen.get('candidate_id') != candidate_id:
        reasons.append('source_packet_frozen_candidate_id_mismatch')
    if family and str(frozen.get('family') or '').strip().lower() != family:
        reasons.append('source_packet_frozen_family_mismatch')
    required = set(_REQUIRED_RESEARCH_FROZEN_FIELDS)
    required.update(REQUIRED_FROZEN_PARAMETER_FIELDS_BY_FAMILY.get(family, set()))
    missing = sorted(field for field in required if field not in frozen)
    if missing:
        reasons.append('source_packet_missing_research_frozen_fields')
    if 'position_size_notional_usd' in frozen:
        reasons.append('source_packet_contains_shadow_sizing')
    if packet.get('rejection_reasons'):
        reasons.append('source_packet_has_rejections')
    if _contains_forbidden_authority_key(packet):
        reasons.append('source_packet_contains_forbidden_authority_field')
    if not _is_json_serializable(packet):
        reasons.append('source_packet_not_json_serializable')
    return reasons


def _build_admitted_packet(
    source_packet: dict[str, Any],
    *,
    source_packet_path: Path,
    approval: dict[str, Any],
    max_shadow_notional_usd: float,
) -> dict[str, Any]:
    frozen = dict(source_packet.get('frozen_parameters') or {})
    frozen['position_size_notional_usd'] = float(approval['shadow_position_size_notional_usd'])
    admitted = {
        'packet_type': 'fast_desk_shadow_admitted_packet',
        'packet_schema_version': UPSTREAM_RESEARCH_CONTROLLER_SCHEMA_VERSION,
        'source_packet_type': source_packet.get('packet_type'),
        'source_packet_schema_version': source_packet.get('packet_schema_version'),
        'source_research_packet_path': str(source_packet_path),
        'status': 'shadow_admitted_requires_registry_registration',
        'candidate_id': source_packet.get('candidate_id'),
        'family': source_packet.get('family'),
        'packet_role': 'shadow_admitted_exact_candidate_packet',
        'promotion_boundary': CONTROLLER_SHADOW_ADMITTED_BOUNDARY,
        'shadow_admissible': True,
        'manifest': source_packet.get('manifest') or {},
        'parent_candidate_ids': list(source_packet.get('parent_candidate_ids') or []),
        'generation_source': source_packet.get('generation_source') or {},
        'theory_statement': source_packet.get('theory_statement'),
        'invalidation_rule': source_packet.get('invalidation_rule'),
        'frozen_parameters': frozen,
        'discovery_window_summary': source_packet.get('discovery_window_summary') or {},
        'holdout_window_summary': source_packet.get('holdout_window_summary') or {},
        'stability_summary': source_packet.get('stability_summary') or {},
        'neighbor_candidate_ids': list(source_packet.get('neighbor_candidate_ids') or []),
        'expected_shadow_behavior': source_packet.get('expected_shadow_behavior') or {},
        'candidate_summary': source_packet.get('candidate_summary') or {},
        'readiness_blockers': list(source_packet.get('readiness_blockers') or []),
        'rejection_reasons': [],
        'operator_safe_summary_line': source_packet.get('operator_safe_summary_line'),
        'admission_controller': {
            'approval_type': approval.get('approval_type'),
            'decision': approval.get('decision'),
            'operator_id': str(approval.get('operator_id') or '').strip(),
            'reviewed_at': approval.get('reviewed_at'),
            'review_reason': str(approval.get('review_reason') or '').strip(),
            'shadow_position_size_notional_usd': float(approval['shadow_position_size_notional_usd']),
            'max_shadow_notional_usd': float(max_shadow_notional_usd),
        },
        'recommended_next_action': 'register_admitted_packet_in_shadow_registry_at_review_boundary',
    }
    return _json_safe(admitted)


def _registry_entry(candidate_id: str, family: str, shadow_config_path: str | Path, packet_path: Path) -> dict[str, Any]:
    return {
        'candidate_id': candidate_id,
        'enabled': True,
        'family': family,
        'config_path': str(shadow_config_path),
        'packet_path': str(packet_path),
        'notes': 'controller shadow-admitted exact candidate; register at review boundary only',
    }


def admit_upstream_research_packets_to_shadow(
    packet_slate: dict[str, Any],
    *,
    approvals: list[dict[str, Any]],
    admitted_packet_root: str | Path | None,
    shadow_config_path: str | Path | None,
    json_out: str | Path | None = None,
    max_admissions: int = 5,
    max_per_family: int = 2,
    max_shadow_notional_usd: float = MAX_SHADOW_ADMISSION_NOTIONAL_USD,
) -> dict[str, Any]:
    early_json_rejection = _json_out_path_rejection(
        json_out,
        shadow_config_path=shadow_config_path,
        source_packet_paths=_raw_source_packet_paths(packet_slate),
        admitted_packet_paths=_prospective_admitted_packet_paths(packet_slate, admitted_packet_root, approvals),
        admitted_packet_root=admitted_packet_root,
    )
    if early_json_rejection:
        return _invalid_controller_slate(
            status='invalid_json_output_path',
            rejection_reason=early_json_rejection,
            packet_slate=packet_slate,
            approvals=approvals,
            json_out=None,
        )
    effective_max_notional, max_notional_rejection = _validate_max_shadow_notional(max_shadow_notional_usd)
    if max_notional_rejection:
        return _invalid_controller_slate(
            status='invalid_controller_controls',
            rejection_reason=max_notional_rejection,
            packet_slate=packet_slate,
            approvals=approvals,
            json_out=json_out,
        )
    assert effective_max_notional is not None

    slate_rejection = _validate_packet_slate_contract(packet_slate)
    if slate_rejection:
        return _invalid_controller_slate(
            status='invalid_packet_slate',
            rejection_reason=slate_rejection,
            packet_slate=packet_slate,
            approvals=approvals,
            json_out=json_out,
        )

    built_candidate_ids = list(packet_slate.get('built_candidate_ids') or [])
    packet_paths = _packet_path_by_candidate_id(packet_slate)
    prospective_admitted_paths: list[Path] = []
    if admitted_packet_root is not None:
        prospective_root = Path(admitted_packet_root)
        prospective_admitted_paths = [prospective_root / f'{candidate_id}.json' for candidate_id in built_candidate_ids]
    protected_json_rejection = _json_out_path_rejection(
        json_out,
        shadow_config_path=shadow_config_path,
        source_packet_paths=list(packet_paths.values()),
        admitted_packet_paths=prospective_admitted_paths,
        admitted_packet_root=admitted_packet_root,
    )
    if protected_json_rejection:
        return _invalid_controller_slate(
            status='invalid_json_output_path',
            rejection_reason=protected_json_rejection,
            packet_slate=packet_slate,
            approvals=approvals,
            json_out=None,
        )

    approval_by_id, approval_rejection = _approval_index(approvals)
    if approval_rejection:
        return _invalid_controller_slate(
            status='invalid_approval_contract',
            rejection_reason=approval_rejection,
            packet_slate=packet_slate,
            approvals=approvals,
            json_out=json_out,
        )
    root_rejection = _validate_admitted_packet_root(admitted_packet_root)
    if root_rejection:
        return _invalid_controller_slate(
            status='invalid_admitted_packet_root',
            rejection_reason=root_rejection,
            packet_slate=packet_slate,
            approvals=approvals,
            json_out=json_out,
        )
    config_rejection = _validate_shadow_config_path(shadow_config_path)
    if config_rejection:
        return _invalid_controller_slate(
            status='invalid_shadow_config_path',
            rejection_reason=config_rejection,
            packet_slate=packet_slate,
            approvals=approvals,
            json_out=json_out,
        )

    max_shadow_notional_usd = effective_max_notional
    approved_candidate_ids = list(approval_by_id)
    admitted_candidate_ids: list[str] = []
    rejected_candidate_ids: list[str] = []
    skipped_candidate_ids: list[str] = []
    admitted_packet_paths: list[str] = []
    shadow_registry_entries: list[dict[str, Any]] = []
    candidate_results: list[dict[str, Any]] = []
    family_counts: dict[str, int] = {}
    root = Path(admitted_packet_root)

    for candidate_id in built_candidate_ids:
        if candidate_id not in approval_by_id:
            skipped_candidate_ids.append(candidate_id)
            candidate_results.append(
                {
                    'candidate_id': candidate_id,
                    'status': 'skipped_unapproved',
                    'rejection_reasons': [],
                    'source_packet_path': packet_paths.get(candidate_id),
                    'admitted_packet_path': None,
                }
            )

    for candidate_id in approved_candidate_ids:
        approval = approval_by_id[candidate_id]
        rejection_reasons = _approval_rejection_reasons(approval, max_shadow_notional_usd=max_shadow_notional_usd)
        if candidate_id not in built_candidate_ids:
            rejection_reasons.append('approval_candidate_not_in_built_packet_slate')
        source_packet_path_raw = packet_paths.get(candidate_id)
        source_packet = None
        source_packet_path = Path(source_packet_path_raw) if source_packet_path_raw else None
        if source_packet_path is None:
            rejection_reasons.append('source_packet_path_missing_from_slate')
        else:
            source_packet, source_error = _read_json(source_packet_path)
            if source_error:
                rejection_reasons.append(source_error)
            elif source_packet is not None:
                rejection_reasons.extend(_validate_source_research_packet(source_packet, candidate_id=candidate_id))
        if len(admitted_candidate_ids) >= max_admissions:
            rejection_reasons.append('max_admissions_reached')

        family = str((source_packet or {}).get('family') or '').strip().lower()
        if family and family_counts.get(family, 0) >= max_per_family:
            rejection_reasons.append('max_family_admissions_reached')

        if rejection_reasons:
            rejected_candidate_ids.append(candidate_id)
            candidate_results.append(
                {
                    'candidate_id': candidate_id,
                    'status': 'rejected',
                    'rejection_reasons': sorted(set(rejection_reasons)),
                    'source_packet_path': str(source_packet_path) if source_packet_path else None,
                    'admitted_packet_path': None,
                }
            )
            continue

        assert source_packet is not None
        assert source_packet_path is not None
        packet_path, packet_path_rejection = _candidate_packet_path(root, candidate_id)
        if packet_path_rejection:
            rejected_candidate_ids.append(candidate_id)
            candidate_results.append(
                {
                    'candidate_id': candidate_id,
                    'status': 'rejected',
                    'rejection_reasons': [packet_path_rejection],
                    'source_packet_path': str(source_packet_path),
                    'admitted_packet_path': None,
                }
            )
            continue
        assert packet_path is not None
        if _same_path(packet_path, source_packet_path):
            rejected_candidate_ids.append(candidate_id)
            candidate_results.append(
                {
                    'candidate_id': candidate_id,
                    'status': 'rejected',
                    'rejection_reasons': ['admitted_packet_path_matches_source_packet_path'],
                    'source_packet_path': str(source_packet_path),
                    'admitted_packet_path': None,
                }
            )
            continue
        admitted_packet = _build_admitted_packet(
            source_packet,
            source_packet_path=source_packet_path,
            approval=approval,
            max_shadow_notional_usd=max_shadow_notional_usd,
        )
        packet_validation_errors = _validate_packet(admitted_packet)
        admission_rejection = _shadow_admission_rejection_reason(admitted_packet)
        generated_rejections = []
        if packet_validation_errors:
            generated_rejections.append('generated_packet_failed_shadow_runtime_validation')
        if admission_rejection:
            generated_rejections.append('generated_packet_failed_shadow_admission_guard')
        if generated_rejections:
            rejected_candidate_ids.append(candidate_id)
            candidate_results.append(
                {
                    'candidate_id': candidate_id,
                    'status': 'rejected',
                    'rejection_reasons': generated_rejections,
                    'missing_packet_fields': packet_validation_errors,
                    'source_packet_path': str(source_packet_path),
                    'admitted_packet_path': None,
                }
            )
            continue
        _write_json(admitted_packet, packet_path)
        admitted_candidate_ids.append(candidate_id)
        admitted_packet_paths.append(str(packet_path))
        family_counts[family] = family_counts.get(family, 0) + 1
        shadow_registry_entries.append(_registry_entry(candidate_id, family, shadow_config_path, packet_path))
        candidate_results.append(
            {
                'candidate_id': candidate_id,
                'status': 'shadow_admitted_packet_built',
                'rejection_reasons': [],
                'source_packet_path': str(source_packet_path),
                'admitted_packet_path': str(packet_path),
            }
        )

    if admitted_candidate_ids and rejected_candidate_ids:
        status = 'degraded'
        recommended_next_action = 'register_admitted_packets_only_after_reviewing_rejected_candidates'
    elif admitted_candidate_ids:
        status = 'ready'
        recommended_next_action = 'register_shadow_registry_entries_at_review_boundary'
    elif rejected_candidate_ids:
        status = 'blocked'
        recommended_next_action = 'reject_before_shadow_registry_registration'
    else:
        status = 'empty'
        recommended_next_action = 'no_explicit_shadow_approvals_supplied'

    payload = {
        'packet_type': 'fast_desk_upstream_research_controller_slate',
        'packet_schema_version': UPSTREAM_RESEARCH_CONTROLLER_SCHEMA_VERSION,
        'status': status,
        'promotion_boundary': CONTROLLER_SLATE_PROMOTION_BOUNDARY,
        'source_packet_slate_type': packet_slate.get('packet_type'),
        'source_packet_slate_status': packet_slate.get('status'),
        'approval_candidate_ids': approved_candidate_ids,
        'admitted_candidate_ids': admitted_candidate_ids,
        'rejected_candidate_ids': rejected_candidate_ids,
        'skipped_candidate_ids': skipped_candidate_ids,
        'shadow_admissible_count': len(admitted_candidate_ids),
        'admitted_packet_paths': admitted_packet_paths,
        'shadow_registry_entries': shadow_registry_entries,
        'candidate_results': candidate_results,
        'rejection_reasons': [],
        'recommended_next_action': recommended_next_action,
    }
    payload = _json_safe(payload)
    _write_json_if_requested(payload, json_out)
    return payload


__all__ = [
    'CONTROLLER_SHADOW_ADMITTED_BOUNDARY',
    'CONTROLLER_SLATE_PROMOTION_BOUNDARY',
    'MAX_SHADOW_ADMISSION_NOTIONAL_USD',
    'UPSTREAM_RESEARCH_CONTROLLER_SCHEMA_VERSION',
    'admit_upstream_research_packets_to_shadow',
]
