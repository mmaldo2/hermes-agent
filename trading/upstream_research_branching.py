from __future__ import annotations

from collections import Counter
import re
from typing import Any


DEFAULT_SYMBOLS = ['BTC-USD', 'ETH-USD', 'SOL-USD']
US_EXTENDED_SESSION = {'name': 'us_extended', 'start_hour_utc': 13, 'end_hour_utc': 22, 'timezone': 'UTC'}
US_OVERLAP_SESSION = {'name': 'us_overlap', 'start_hour_utc': 13, 'end_hour_utc': 20, 'timezone': 'UTC'}


def blocker_counts_from_autoresearch(autoresearch_payload: dict[str, Any]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for candidate in autoresearch_payload.get('top_candidates') or []:
        for blocker in candidate.get('readiness_blockers') or []:
            counts[str(blocker)] += 1
    return dict(counts.most_common())


def _symbol_slug(symbol: str) -> str:
    slug = str(symbol).strip().lower()
    slug = re.sub(r'[^a-z0-9]+', '-', slug)
    return slug.strip('-')


def _dedupe_symbols(symbols: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for symbol in symbols:
        symbol_text = str(symbol).strip()
        if not symbol_text:
            continue
        key = _symbol_slug(symbol_text)
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(symbol_text)
    return deduped


def infer_symbols(autoresearch_payload: dict[str, Any], symbols: list[str] | None = None) -> list[str]:
    if symbols is not None:
        return _dedupe_symbols(list(symbols))
    inferred: list[str] = []
    seen: set[str] = set()
    for candidate in autoresearch_payload.get('top_candidates') or []:
        for symbol in (candidate.get('per_asset_avg_return_pct') or {}).keys():
            symbol_text = str(symbol).strip()
            key = _symbol_slug(symbol_text)
            if key and key not in seen:
                seen.add(key)
                inferred.append(symbol_text)
    return inferred or list(DEFAULT_SYMBOLS)


def parent_candidate_ids(autoresearch_payload: dict[str, Any], limit: int = 5) -> list[str]:
    ids: list[str] = []
    for candidate in (autoresearch_payload.get('top_candidates') or [])[:limit]:
        candidate_id = candidate.get('candidate_id')
        if candidate_id:
            ids.append(str(candidate_id))
    return ids


def dominant_family(autoresearch_payload: dict[str, Any]) -> str:
    families = [
        str(candidate.get('family'))
        for candidate in autoresearch_payload.get('top_candidates') or []
        if candidate.get('family')
    ]
    if not families:
        return 'breakout_activity'
    return Counter(families).most_common(1)[0][0]


def _first_candidate(autoresearch_payload: dict[str, Any]) -> dict[str, Any]:
    candidates = autoresearch_payload.get('top_candidates') or []
    return dict(candidates[0]) if candidates else {}


def _session_from_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    if candidate.get('session_window_name') and candidate.get('session_start_hour_utc') is not None and candidate.get('session_end_hour_utc') is not None:
        return {
            'name': str(candidate['session_window_name']),
            'start_hour_utc': int(candidate['session_start_hour_utc']),
            'end_hour_utc': int(candidate['session_end_hour_utc']),
            'timezone': 'UTC',
        }
    return dict(US_OVERLAP_SESSION)


def _base_entry_parameters(candidate: dict[str, Any]) -> dict[str, Any]:
    keys = [
        'compression_threshold_pct',
        'breakout_buffer_pct',
        'breakout_lookback_bars',
        'compression_lookback_bars',
        'trend_lookback_bars',
        'activity_ratio_threshold',
        'retest_tolerance_pct',
        'peer_confirmation_min_count',
        'peer_breakout_tolerance_pct',
    ]
    return {key: candidate[key] for key in keys if key in candidate and candidate[key] is not None}


def _base_exit_parameters(candidate: dict[str, Any]) -> dict[str, Any]:
    mapping = {
        'stop_loss_pct': 'stop_loss_pct',
        'take_profit_pct': 'take_profit_pct',
        'max_holding_bars': 'max_holding_bars',
        'exit_on_trend_break': 'exit_on_trend_break',
    }
    return {
        target_key: candidate[source_key]
        for source_key, target_key in mapping.items()
        if source_key in candidate and candidate[source_key] is not None
    }


def _spec(
    *,
    branch_id: str,
    family: str,
    universe: list[str],
    session_policy: dict[str, Any],
    source_blockers: list[str],
    parent_ids: list[str],
    expected_edge_statement: str,
    invalidation_rule: str,
    entry_parameters: dict[str, Any] | None = None,
    exit_parameters: dict[str, Any] | None = None,
    filters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        'branch_id': branch_id,
        'family': family,
        'universe': list(universe),
        'session_policy': dict(session_policy),
        'entry_parameters': dict(entry_parameters or {}),
        'exit_parameters': dict(exit_parameters or {}),
        'filters': list(filters or []),
        'expected_edge_statement': expected_edge_statement,
        'invalidation_rule': invalidation_rule,
        'generation_source': {
            'type': 'blocker_mining',
            'source_blockers': list(source_blockers),
        },
        'parent_candidate_ids': list(parent_ids),
    }


def generate_branch_specs(
    autoresearch_payload: dict[str, Any],
    *,
    symbols: list[str] | None = None,
    max_specs: int = 12,
) -> list[dict[str, Any]]:
    if max_specs < 1:
        return []
    top_candidates = autoresearch_payload.get('top_candidates') or []
    if not top_candidates:
        return []

    counts = blocker_counts_from_autoresearch(autoresearch_payload)
    active_symbols = infer_symbols(autoresearch_payload, symbols)
    source_family = dominant_family(autoresearch_payload)
    first = _first_candidate(autoresearch_payload)
    base_session = _session_from_candidate(first)
    parent_ids = parent_candidate_ids(autoresearch_payload)
    base_entry = _base_entry_parameters(first)
    base_exit = _base_exit_parameters(first)

    specs: list[dict[str, Any]] = []

    if counts.get('negative_asset_average'):
        for symbol in active_symbols:
            specs.append(
                _spec(
                    branch_id=f'asset-specific-{_symbol_slug(symbol)}-{source_family}',
                    family=source_family,
                    universe=[symbol],
                    session_policy=base_session,
                    source_blockers=['negative_asset_average'],
                    parent_ids=parent_ids,
                    entry_parameters=base_entry,
                    exit_parameters=base_exit,
                    expected_edge_statement=f'{symbol} may carry an asset-specific {source_family} edge that the cross-asset sweep diluted.',
                    invalidation_rule='Reject if the single-asset branch fails discovery/holdout stress positivity or collapses below minimum trade count.',
                )
            )
        specs.append(
            _spec(
                branch_id=f'leadership-gated-{source_family}',
                family='breakout_leadership',
                universe=active_symbols,
                session_policy=base_session,
                source_blockers=['negative_asset_average'],
                parent_ids=parent_ids,
                expected_edge_statement='A leadership gate may explain why one asset appears profitable while the equal cross-asset requirement fails.',
                invalidation_rule='Reject if leader/follower conditioning does not improve per-asset contribution and stress-positive behavior.',
            )
        )

    if counts.get('session_concentration_too_high'):
        session_entry = dict(base_entry)
        specs.append(
            _spec(
                branch_id=f'session-structure-{source_family}',
                family=source_family,
                universe=active_symbols,
                session_policy=dict(US_EXTENDED_SESSION),
                source_blockers=['session_concentration_too_high'],
                parent_ids=parent_ids,
                entry_parameters=session_entry,
                exit_parameters=base_exit,
                expected_edge_statement='A broader adjacent session may distinguish a narrow-session artifact from a repeatable session-structure edge.',
                invalidation_rule='Reject if broader session exposure only dilutes returns or leaves session concentration pathological.',
            )
        )

    if counts.get('stress_non_positive'):
        stress_entry = dict(base_entry)
        if 'activity_ratio_threshold' in stress_entry:
            stress_entry['activity_ratio_threshold'] = max(float(stress_entry['activity_ratio_threshold']), 1.15)
        stress_exit = dict(base_exit)
        stress_exit.update({'stop_loss_pct': 1.0, 'take_profit_pct': 4.0, 'max_holding_bars': 12})
        specs.append(
            _spec(
                branch_id=f'stress-margin-{source_family}',
                family=source_family,
                universe=active_symbols,
                session_policy=base_session,
                source_blockers=['stress_non_positive'],
                parent_ids=parent_ids,
                entry_parameters=stress_entry,
                exit_parameters=stress_exit,
                filters=[
                    {
                        'filter_id': 'stress_positive_required',
                        'parameters': {'min_stress_avg_net_return_pct': 0.0},
                    }
                ],
                expected_edge_statement='Higher-confirmation, wider-target variants may create enough gross edge to survive stress execution assumptions.',
                invalidation_rule='Reject if the branch remains stress-non-positive after tightening entry quality and widening reward/risk.',
            )
        )

    return specs[:max_specs]


__all__ = [
    'blocker_counts_from_autoresearch',
    'dominant_family',
    'generate_branch_specs',
    'infer_symbols',
    'parent_candidate_ids',
]
