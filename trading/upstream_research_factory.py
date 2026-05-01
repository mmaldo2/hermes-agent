from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from trading.research_family_library import build_manifest_from_family, expand_family_templates
from trading.research_manifest import write_research_manifest
from trading.upstream_research_branching import (
    blocker_counts_from_autoresearch,
    generate_branch_specs,
    parent_candidate_ids,
)


def generate_manifests_from_templates(
    *,
    families: list[str] | None = None,
    universe: list[str],
    session_policies: list[dict[str, Any]] | None = None,
    max_manifests: int = 16,
) -> list[dict[str, Any]]:
    return expand_family_templates(
        families=families,
        universe=universe,
        session_policies=session_policies,
        candidate_prefix='template',
        max_manifests=max_manifests,
    )


def generate_manifests_from_blockers(
    autoresearch_payload: dict[str, Any],
    *,
    symbols: list[str] | None = None,
    source_artifact: str | None = None,
    max_manifests: int = 12,
) -> list[dict[str, Any]]:
    specs = generate_branch_specs(autoresearch_payload, symbols=symbols, max_specs=max_manifests)
    manifests: list[dict[str, Any]] = []
    for spec in specs:
        generation_source = dict(spec['generation_source'])
        if source_artifact:
            generation_source['source_artifact'] = source_artifact
        manifest = build_manifest_from_family(
            spec['family'],
            candidate_id=spec['branch_id'],
            universe=spec['universe'],
            session_policy=spec['session_policy'],
            generation_source=generation_source,
            parent_candidate_ids=spec['parent_candidate_ids'],
            entry_parameters=spec.get('entry_parameters') or None,
            exit_parameters=spec.get('exit_parameters') or None,
            filters=spec.get('filters') or None,
            expected_edge_statement=spec['expected_edge_statement'],
            invalidation_rule=spec['invalidation_rule'],
        )
        manifests.append(manifest)
    return manifests


def generate_manifest_slate(
    autoresearch_payload: dict[str, Any],
    *,
    symbols: list[str] | None = None,
    source_artifact: str | None = None,
    max_manifests: int = 12,
) -> dict[str, Any]:
    top_candidates = list(autoresearch_payload.get('top_candidates') or [])
    survivors = list(autoresearch_payload.get('survivors') or [])
    packet_paths = list(autoresearch_payload.get('packet_paths') or [])
    source_summary = {
        'source_artifact': source_artifact,
        'top_candidate_count': len(top_candidates),
        'survivor_count': len(survivors),
        'packet_count': len(packet_paths),
        'parent_candidate_ids': parent_candidate_ids(autoresearch_payload),
        'blocker_counts': blocker_counts_from_autoresearch(autoresearch_payload),
    }
    if not top_candidates:
        return {
            'packet_type': 'fast_desk_upstream_research_manifest_slate',
            'status': 'no_source_candidates',
            'source_summary': source_summary,
            'manifest_count': 0,
            'manifests': [],
            'recommended_next_action': 'run_autoresearch_first',
        }

    manifests = generate_manifests_from_blockers(
        autoresearch_payload,
        symbols=symbols,
        source_artifact=source_artifact,
        max_manifests=max_manifests,
    )
    return {
        'packet_type': 'fast_desk_upstream_research_manifest_slate',
        'status': 'ready' if manifests else 'no_actionable_manifest_branches',
        'source_summary': source_summary,
        'manifest_count': len(manifests),
        'manifests': manifests,
        'recommended_next_action': 'evaluate_manifests_in_discovery_then_holdout_before_shadow',
    }


def write_manifest_slate(slate: dict[str, Any], json_out: str | Path) -> dict[str, Any]:
    out_path = Path(json_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(slate, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return slate


def write_manifest_artifacts(manifests: list[dict[str, Any]], root: str | Path) -> list[str]:
    artifact_root = Path(root)
    artifact_root.mkdir(parents=True, exist_ok=True)
    candidate_ids = [str(manifest['candidate_id']) for manifest in manifests]
    duplicates = sorted({candidate_id for candidate_id in candidate_ids if candidate_ids.count(candidate_id) > 1})
    if duplicates:
        raise ValueError(f'duplicate candidate_id(s) would overwrite manifest artifacts: {", ".join(duplicates)}')
    paths: list[str] = []
    for manifest in manifests:
        path = artifact_root / f"{manifest['candidate_id']}.json"
        write_research_manifest(manifest, path)
        paths.append(str(path))
    return paths


__all__ = [
    'generate_manifest_slate',
    'generate_manifests_from_blockers',
    'generate_manifests_from_templates',
    'write_manifest_artifacts',
    'write_manifest_slate',
]
