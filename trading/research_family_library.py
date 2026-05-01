from __future__ import annotations

import copy
import re
from typing import Any

from trading.research_family_templates import FAMILY_TEMPLATES
from trading.research_manifest import validate_research_manifest


class ResearchFamilyLibraryError(ValueError):
    """Raised when the upstream research family library is used incorrectly."""


def _slug(value: Any) -> str:
    token = str(value).strip().lower()
    token = token.replace('.', 'p').replace('-', '-').replace(' ', '-')
    token = re.sub(r'[^a-z0-9_-]+', '-', token)
    return token.strip('-') or 'x'


def list_family_ids() -> list[str]:
    return sorted(FAMILY_TEMPLATES)


def get_family_template(family: str) -> dict[str, Any]:
    if family not in FAMILY_TEMPLATES:
        raise ResearchFamilyLibraryError(f'unknown research family: {family}')
    return copy.deepcopy(FAMILY_TEMPLATES[family])


def list_family_templates() -> list[dict[str, Any]]:
    return [get_family_template(family) for family in list_family_ids()]


def _merge_parameters(template: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    merged = copy.deepcopy(template)
    merged.setdefault('parameters', {})
    if overrides:
        merged['parameters'].update(copy.deepcopy(overrides))
    return merged


def build_manifest_from_family(
    family: str,
    *,
    candidate_id: str,
    universe: list[str],
    session_policy: dict[str, Any] | None = None,
    generation_source: dict[str, Any] | None = None,
    parent_candidate_ids: list[str] | None = None,
    entry_parameters: dict[str, Any] | None = None,
    exit_parameters: dict[str, Any] | None = None,
    filters: list[dict[str, Any]] | None = None,
    regime_target: dict[str, Any] | None = None,
    expected_edge_statement: str | None = None,
    invalidation_rule: str | None = None,
    risk_envelope: dict[str, Any] | None = None,
) -> dict[str, Any]:
    template = get_family_template(family)
    manifest = {
        'candidate_id': candidate_id,
        'family': family,
        'universe': list(universe),
        'session_policy': copy.deepcopy(session_policy or template['default_session_policy']),
        'entry_template': _merge_parameters(template['entry_template'], entry_parameters),
        'exit_template': _merge_parameters(template['exit_template'], exit_parameters),
        'filters': copy.deepcopy(filters if filters is not None else template['default_filters']),
        'regime_target': copy.deepcopy(regime_target or template['regime_target']),
        'expected_edge_statement': expected_edge_statement or template['expected_edge_statement'],
        'invalidation_rule': invalidation_rule or template['invalidation_rule'],
        'risk_envelope': copy.deepcopy(
            risk_envelope
            or {
                'max_notional_usd': 50.0,
                'max_open_positions': 1,
                'execution_profile': 'research_only_no_execution',
            }
        ),
        'generation_source': copy.deepcopy(
            generation_source
            or {
                'type': 'template_expansion',
                'source': 'research_family_library',
            }
        ),
        'parent_candidate_ids': list(parent_candidate_ids or []),
    }
    return validate_research_manifest(manifest)


def expand_family_templates(
    *,
    families: list[str] | None = None,
    universe: list[str],
    session_policies: list[dict[str, Any]] | None = None,
    candidate_prefix: str = 'template',
    max_manifests: int = 16,
) -> list[dict[str, Any]]:
    if max_manifests < 1:
        return []
    selected_families = list_family_ids() if families is None else list(families)
    policies_by_family = []
    for family in selected_families:
        template = get_family_template(family)
        policies = [template['default_session_policy']] if session_policies is None else list(session_policies)
        policies_by_family.append((family, policies))

    manifests: list[dict[str, Any]] = []
    for family, policies in policies_by_family:
        for policy_index, policy in enumerate(policies, start=1):
            session_name = _slug(policy.get('name', f'session-{policy_index}'))
            candidate_id = _slug(f'{candidate_prefix}-{family}-{session_name}-{policy_index}')
            manifest = build_manifest_from_family(
                family,
                candidate_id=candidate_id,
                universe=universe,
                session_policy=policy,
                generation_source={
                    'type': 'template_expansion',
                    'source': 'research_family_library',
                    'family': family,
                    'session_policy': policy.get('name'),
                },
            )
            manifests.append(manifest)
            if len(manifests) >= max_manifests:
                return manifests
    return manifests


__all__ = [
    'ResearchFamilyLibraryError',
    'build_manifest_from_family',
    'expand_family_templates',
    'get_family_template',
    'list_family_ids',
    'list_family_templates',
]
