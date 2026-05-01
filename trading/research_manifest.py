from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import Any

import yaml

MANIFEST_SCHEMA_VERSION = 'fast_desk_research_manifest_v1'
PROMOTION_BOUNDARY = 'research_only_manifest_not_runtime_config'

ALLOWED_FAMILIES = {
    'breakout_basic',
    'breakout_activity',
    'breakout_leadership',
    'breakout_retest',
    'failed_breakout_reversion',
    'event_shock_fade',
    'relative_strength_continuation',
    'regime_gated_breakout',
}

FAMILY_ENTRY_TEMPLATE_IDS = {
    'breakout_basic': {'breakout_basic'},
    'breakout_activity': {'breakout_activity'},
    'breakout_leadership': {'breakout_leadership'},
    'breakout_retest': {'breakout_retest'},
    'failed_breakout_reversion': {'failed_breakout_reversion'},
    'event_shock_fade': {'event_shock_fade'},
    'relative_strength_continuation': {'relative_strength_continuation'},
    'regime_gated_breakout': {'regime_gated_breakout'},
}

FAMILY_EXIT_TEMPLATE_IDS = {
    'breakout_basic': {'stop_take_hold'},
    'breakout_activity': {'stop_take_hold'},
    'breakout_leadership': {'stop_take_hold'},
    'breakout_retest': {'stop_take_hold'},
    'failed_breakout_reversion': {'mean_reversion_stop_take_hold'},
    'event_shock_fade': {'shock_fade_stop_take_hold'},
    'relative_strength_continuation': {'stop_take_hold'},
    'regime_gated_breakout': {'stop_take_hold'},
}

REQUIRED_FIELDS = (
    'candidate_id',
    'family',
    'universe',
    'session_policy',
    'entry_template',
    'exit_template',
    'filters',
    'regime_target',
    'expected_edge_statement',
    'invalidation_rule',
    'risk_envelope',
    'generation_source',
)

OPTIONAL_TOP_LEVEL_FIELDS = (
    'manifest_version',
    'promotion_boundary',
    'parent_candidate_ids',
    'metadata',
)
ALLOWED_TOP_LEVEL_FIELDS = set(REQUIRED_FIELDS) | set(OPTIONAL_TOP_LEVEL_FIELDS)

FORBIDDEN_EXECUTION_KEYS = {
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
_NORMALIZED_FORBIDDEN_EXECUTION_KEYS = {re.sub(r'[^a-z0-9]+', '', key.lower()) for key in FORBIDDEN_EXECUTION_KEYS}

ALLOWED_RISK_EXECUTION_PROFILES = {
    'research_only_no_execution',
    'paper_research_only',
    'shadow_research_only',
}
ALLOWED_RISK_ENVELOPE_FIELDS = {
    'max_notional_usd',
    'max_open_positions',
    'execution_profile',
}
MAX_RESEARCH_NOTIONAL_USD = 100.0
MAX_RESEARCH_OPEN_POSITIONS = 2

_CANDIDATE_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{2,127}$')


class ResearchManifestValidationError(ValueError):
    """Raised when an upstream research manifest violates the V1 contract."""


def schema_path() -> Path:
    return Path(__file__).with_name('research_manifest_schema.json')


def load_manifest_schema() -> dict[str, Any]:
    return json.loads(schema_path().read_text(encoding='utf-8'))


def _normalized_key(key: Any) -> str:
    return re.sub(r'[^a-z0-9]+', '', str(key).lower())


def _reject_forbidden_keys(value: Any, path: str = '$') -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            if _normalized_key(key_text) in _NORMALIZED_FORBIDDEN_EXECUTION_KEYS:
                raise ResearchManifestValidationError(
                    f"research manifest contains forbidden runtime/executable field {path}.{key_text}"
                )
            _reject_forbidden_keys(child, f'{path}.{key_text}')
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_forbidden_keys(child, f'{path}[{index}]')


def _require_mapping(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ResearchManifestValidationError(f'{field} must be an object')
    return value


def _require_non_empty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResearchManifestValidationError(f'{field} must be a non-empty string')
    return value.strip()


def _require_string_list(value: Any, field: str, *, min_items: int = 0) -> list[str]:
    if not isinstance(value, list):
        raise ResearchManifestValidationError(f'{field} must be a list')
    if len(value) < min_items:
        raise ResearchManifestValidationError(f'{field} must contain at least {min_items} item(s)')
    out: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise ResearchManifestValidationError(f'{field}[{index}] must be a non-empty string')
        out.append(item.strip())
    return out


def _require_bounded_float(value: Any, field: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ResearchManifestValidationError(f'{field} must be a number')
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ResearchManifestValidationError(f'{field} must be finite')
    if numeric < minimum or numeric > maximum:
        raise ResearchManifestValidationError(f'{field} must be between {minimum:g} and {maximum:g}')
    return numeric


def _require_bounded_int(value: Any, field: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResearchManifestValidationError(f'{field} must be an integer')
    if value < minimum or value > maximum:
        raise ResearchManifestValidationError(f'{field} must be between {minimum} and {maximum}')
    return value


def _validate_session_policy(value: Any) -> dict[str, Any]:
    session = _require_mapping(value, 'session_policy')
    allowed = {'name', 'start_hour_utc', 'end_hour_utc', 'timezone'}
    unknown = sorted(set(session) - allowed)
    if unknown:
        raise ResearchManifestValidationError(f'session_policy contains unknown field(s): {", ".join(unknown)}')
    _require_non_empty_string(session.get('name'), 'session_policy.name')
    start = session.get('start_hour_utc')
    end = session.get('end_hour_utc')
    if not isinstance(start, int) or not 0 <= start <= 23:
        raise ResearchManifestValidationError('session_policy.start_hour_utc must be an integer in [0, 23]')
    if not isinstance(end, int) or not 1 <= end <= 24:
        raise ResearchManifestValidationError('session_policy.end_hour_utc must be an integer in [1, 24]')
    if start == end:
        raise ResearchManifestValidationError('session_policy start and end must define a non-empty window')
    if 'timezone' in session:
        _require_non_empty_string(session['timezone'], 'session_policy.timezone')
    return session


def _validate_template(value: Any, field: str) -> dict[str, Any]:
    template = _require_mapping(value, field)
    allowed = {'template_id', 'parameters'}
    unknown = sorted(set(template) - allowed)
    if unknown:
        raise ResearchManifestValidationError(f'{field} contains unknown field(s): {", ".join(unknown)}')
    _require_non_empty_string(template.get('template_id'), f'{field}.template_id')
    parameters = template.get('parameters')
    if not isinstance(parameters, dict):
        raise ResearchManifestValidationError(f'{field}.parameters must be an object')
    return template


def _validate_filter_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ResearchManifestValidationError('filters must be a list')
    filters: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ResearchManifestValidationError(f'filters[{index}] must be an object')
        filters.append(item)
    return filters


def _validate_risk_envelope(value: Any) -> dict[str, Any]:
    risk = _require_mapping(value, 'risk_envelope')
    if not risk:
        raise ResearchManifestValidationError('risk_envelope must not be empty')
    unknown = sorted(set(risk) - ALLOWED_RISK_ENVELOPE_FIELDS)
    if unknown:
        raise ResearchManifestValidationError(f'risk_envelope contains unknown field(s): {", ".join(unknown)}')
    profile = _require_non_empty_string(risk.get('execution_profile'), 'risk_envelope.execution_profile')
    if profile not in ALLOWED_RISK_EXECUTION_PROFILES:
        allowed = ', '.join(sorted(ALLOWED_RISK_EXECUTION_PROFILES))
        raise ResearchManifestValidationError(f'risk_envelope.execution_profile must be one of: {allowed}')
    risk['execution_profile'] = profile
    risk['max_notional_usd'] = _require_bounded_float(
        risk.get('max_notional_usd'),
        'risk_envelope.max_notional_usd',
        minimum=0.0,
        maximum=MAX_RESEARCH_NOTIONAL_USD,
    )
    if risk['max_notional_usd'] <= 0:
        raise ResearchManifestValidationError('risk_envelope.max_notional_usd must be positive')
    risk['max_open_positions'] = _require_bounded_int(
        risk.get('max_open_positions'),
        'risk_envelope.max_open_positions',
        minimum=1,
        maximum=MAX_RESEARCH_OPEN_POSITIONS,
    )
    return risk


def _validate_family_template_compatibility(manifest: dict[str, Any]) -> None:
    family = manifest['family']
    entry_template_id = manifest['entry_template']['template_id']
    if entry_template_id not in FAMILY_ENTRY_TEMPLATE_IDS[family]:
        allowed = ', '.join(sorted(FAMILY_ENTRY_TEMPLATE_IDS[family]))
        raise ResearchManifestValidationError(
            f'entry_template.template_id must be compatible with family {family}: {allowed}'
        )
    exit_template_id = manifest['exit_template']['template_id']
    if exit_template_id not in FAMILY_EXIT_TEMPLATE_IDS[family]:
        allowed = ', '.join(sorted(FAMILY_EXIT_TEMPLATE_IDS[family]))
        raise ResearchManifestValidationError(
            f'exit_template.template_id must be compatible with family {family}: {allowed}'
        )


def validate_research_manifest(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a research-only candidate manifest.

    The manifest is a non-code hypothesis surface. It can feed deterministic
    research evaluation, but it cannot carry executable code, runtime config
    paths, DB paths, shadow registries, paper config, live config, or hot-path
    entrypoints.
    """
    if not isinstance(raw, dict):
        raise ResearchManifestValidationError('research manifest must be an object')

    _reject_forbidden_keys(raw)
    unknown_top_level = sorted(set(raw) - ALLOWED_TOP_LEVEL_FIELDS)
    if unknown_top_level:
        raise ResearchManifestValidationError(f'unknown top-level field(s): {", ".join(unknown_top_level)}')

    manifest = copy.deepcopy(raw)

    missing = [field for field in REQUIRED_FIELDS if field not in manifest]
    if missing:
        raise ResearchManifestValidationError(f'missing required field(s): {", ".join(missing)}')

    version = manifest.setdefault('manifest_version', MANIFEST_SCHEMA_VERSION)
    if version != MANIFEST_SCHEMA_VERSION:
        raise ResearchManifestValidationError(f'manifest_version must be {MANIFEST_SCHEMA_VERSION}')

    boundary = manifest.setdefault('promotion_boundary', PROMOTION_BOUNDARY)
    if boundary != PROMOTION_BOUNDARY:
        raise ResearchManifestValidationError(f'promotion_boundary must be {PROMOTION_BOUNDARY}')

    candidate_id = _require_non_empty_string(manifest['candidate_id'], 'candidate_id')
    if not _CANDIDATE_ID_RE.match(candidate_id):
        raise ResearchManifestValidationError(
            'candidate_id must be lowercase kebab/snake style and 3-128 characters'
        )
    manifest['candidate_id'] = candidate_id

    family = _require_non_empty_string(manifest['family'], 'family')
    if family not in ALLOWED_FAMILIES:
        allowed = ', '.join(sorted(ALLOWED_FAMILIES))
        raise ResearchManifestValidationError(f'family must be one of: {allowed}')
    manifest['family'] = family

    manifest['universe'] = _require_string_list(manifest['universe'], 'universe', min_items=1)
    manifest['session_policy'] = _validate_session_policy(manifest['session_policy'])
    manifest['entry_template'] = _validate_template(manifest['entry_template'], 'entry_template')
    manifest['exit_template'] = _validate_template(manifest['exit_template'], 'exit_template')
    manifest['filters'] = _validate_filter_list(manifest['filters'])
    manifest['regime_target'] = _require_mapping(manifest['regime_target'], 'regime_target')
    if not manifest['regime_target']:
        raise ResearchManifestValidationError('regime_target must not be empty')
    manifest['expected_edge_statement'] = _require_non_empty_string(
        manifest['expected_edge_statement'],
        'expected_edge_statement',
    )
    manifest['invalidation_rule'] = _require_non_empty_string(
        manifest['invalidation_rule'],
        'invalidation_rule',
    )
    manifest['risk_envelope'] = _validate_risk_envelope(manifest['risk_envelope'])
    manifest['generation_source'] = _require_mapping(manifest['generation_source'], 'generation_source')
    if not manifest['generation_source']:
        raise ResearchManifestValidationError('generation_source must not be empty')
    if 'type' in manifest['generation_source']:
        _require_non_empty_string(manifest['generation_source']['type'], 'generation_source.type')

    manifest['parent_candidate_ids'] = _require_string_list(
        manifest.get('parent_candidate_ids', []),
        'parent_candidate_ids',
    )
    if 'metadata' in manifest:
        manifest['metadata'] = _require_mapping(manifest['metadata'], 'metadata')

    _validate_family_template_compatibility(manifest)
    return manifest


def load_research_manifest(path: str | Path) -> dict[str, Any]:
    manifest_path = Path(path)
    text = manifest_path.read_text(encoding='utf-8')
    suffix = manifest_path.suffix.lower()
    if suffix in {'.yaml', '.yml'}:
        raw = yaml.safe_load(text)
    else:
        raw = json.loads(text)
    return validate_research_manifest(raw)


def write_research_manifest(manifest: dict[str, Any], path: str | Path) -> dict[str, Any]:
    normalized = validate_research_manifest(manifest)
    manifest_path = Path(path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = manifest_path.suffix.lower()
    if suffix in {'.yaml', '.yml'}:
        manifest_path.write_text(yaml.safe_dump(normalized, sort_keys=True), encoding='utf-8')
    else:
        manifest_path.write_text(json.dumps(normalized, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return normalized
