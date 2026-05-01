from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


RESEARCH_ONLY_BOUNDARY = 'research_only_no_runtime_mutation'
NORMAL_PROMOTION_BOUNDARY = 'normal_autoresearch_packet_shadow_gates'

DEFAULT_THEORY_SESSION_WINDOWS = [
    ('europe_us_bridge', 12, 20),
    ('us_overlap', 13, 20),
    ('us_extended', 13, 22),
    ('all_day', 0, 24),
]


def _ordered_unique(values: list[Any]) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for value in values:
        key = repr(value)
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def _numeric_unique(candidates: list[dict[str, Any]], key: str, default: Any) -> list[Any]:
    values = [candidate[key] for candidate in candidates if key in candidate and candidate[key] is not None]
    if not values:
        return [default]
    try:
        return sorted(set(values))
    except TypeError:
        return _ordered_unique(values)


def _session_tuple(candidate: dict[str, Any]) -> tuple[str, int, int] | None:
    name = candidate.get('session_window_name')
    start = candidate.get('session_start_hour_utc')
    end = candidate.get('session_end_hour_utc')
    if name is None or start is None or end is None:
        return None
    return (str(name), int(start), int(end))


def _dominant_family(candidates: list[dict[str, Any]]) -> str:
    families = [str(candidate.get('family')) for candidate in candidates if candidate.get('family')]
    if not families:
        return 'breakout_activity'
    return Counter(families).most_common(1)[0][0]


def _blocker_counts(candidates: list[dict[str, Any]]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for candidate in candidates:
        for blocker in candidate.get('readiness_blockers') or []:
            counts[str(blocker)] += 1
    return dict(counts.most_common())


def _candidate_ids(candidates: list[dict[str, Any]], limit: int = 5) -> list[str]:
    ids = []
    for candidate in candidates[:limit]:
        candidate_id = candidate.get('candidate_id')
        if candidate_id:
            ids.append(str(candidate_id))
    return ids


def _seed_search_space(
    candidates: list[dict[str, Any]],
    *,
    family: str | None = None,
    session_windows: list[tuple[str, int, int]] | None = None,
    overrides: dict[str, list[Any]] | None = None,
) -> dict[str, Any]:
    active_family = family or _dominant_family(candidates)
    family_rows = [candidate for candidate in candidates if candidate.get('family') == active_family] or candidates
    observed_sessions = _ordered_unique([session for candidate in family_rows if (session := _session_tuple(candidate))])
    active_sessions = session_windows or observed_sessions[:3] or [('us_overlap', 13, 20)]
    search_space = {
        'families': [active_family],
        'session_windows': active_sessions,
        'compression_values': _numeric_unique(family_rows, 'compression_threshold_pct', 1.5),
        'buffer_values': _numeric_unique(family_rows, 'breakout_buffer_pct', 0.1),
        'stop_values': _numeric_unique(family_rows, 'stop_loss_pct', 1.0),
        'take_values': _numeric_unique(family_rows, 'take_profit_pct', 3.0),
        'hold_values': _numeric_unique(family_rows, 'max_holding_bars', 8),
        'activity_values': _numeric_unique(family_rows, 'activity_ratio_threshold', 1.0),
        'retest_values': _numeric_unique(family_rows, 'retest_tolerance_pct', 0.2),
        'peer_confirmation_counts': _numeric_unique(family_rows, 'peer_confirmation_min_count', 1),
        'peer_breakout_tolerances': _numeric_unique(family_rows, 'peer_breakout_tolerance_pct', 0.25),
    }
    for key, value in (overrides or {}).items():
        search_space[key] = value
    return search_space


def _make_search(search_id: str, symbols: list[str], search_space: dict[str, Any], objective: str) -> dict[str, Any]:
    return {
        'search_id': search_id,
        'entrypoint': 'trading.intraday_autoresearch.run_autoresearch',
        'symbols': symbols,
        'search_space': search_space,
        'objective': objective,
        'promotion_boundary': NORMAL_PROMOTION_BOUNDARY,
    }


def _asset_specific_hypothesis(top_candidates: list[dict[str, Any]], symbols: list[str]) -> dict[str, Any]:
    family = _dominant_family(top_candidates)
    base_space = _seed_search_space(top_candidates, family=family)
    proposed_searches = [
        _make_search(
            f'asset-specific-{symbol.lower().replace("-", "-")}-{family}',
            [symbol],
            dict(base_space),
            'Test whether the apparent edge is asset-specific instead of forcing one candidate to clear BTC/ETH/SOL together.',
        )
        for symbol in symbols
    ]
    return {
        'hypothesis_id': 'asset_specific_cohorts',
        'source_blockers': ['negative_asset_average'],
        'premise': 'Top candidates fail because a single cross-asset parameter set is being asked to clear assets with different intraday behavior.',
        'intervention': 'Split the upstream research slate into per-symbol cohorts, then only re-admit winners through normal packet and shadow gates.',
        'why_now': 'negative_asset_average is a dominant blocker in the latest autoresearch artifact.',
        'execution_boundary': RESEARCH_ONLY_BOUNDARY,
        'proposed_searches': proposed_searches,
        'evidence_gate': [
            'Each per-symbol search must produce a complete autoresearch artifact.',
            'No paper or shadow admission occurs until an exact packet clears readiness blockers.',
            'If only one asset works, treat it as a new single-asset hypothesis, not as cross-asset proof.',
        ],
    }


def _session_structure_hypothesis(top_candidates: list[dict[str, Any]]) -> dict[str, Any]:
    family = _dominant_family(top_candidates)
    search_space = _seed_search_space(
        top_candidates,
        family=family,
        session_windows=DEFAULT_THEORY_SESSION_WINDOWS,
    )
    return {
        'hypothesis_id': 'session_structure_reframe',
        'source_blockers': ['session_concentration_too_high'],
        'premise': 'The current top rows cluster in narrow session windows, so the gate may be detecting a session-specific microstructure bet rather than a general strategy.',
        'intervention': 'Run a small theory slate that compares broader and adjacent session definitions while keeping the same family and core thresholds.',
        'why_now': 'session_concentration_too_high is present in the latest blocker surface.',
        'execution_boundary': RESEARCH_ONLY_BOUNDARY,
        'proposed_searches': [
            _make_search(
                f'session-structure-{family}',
                [],
                search_space,
                'Distinguish a narrow-session artifact from a repeatable session-structure hypothesis.',
            )
        ],
        'evidence_gate': [
            'Reject if broader sessions only dilute returns without reducing blocker pressure.',
            'Promote only if the resulting exact packet remains legible and clears normal readiness checks.',
        ],
    }


def _stress_margin_hypothesis(top_candidates: list[dict[str, Any]]) -> dict[str, Any]:
    family = _dominant_family(top_candidates)
    search_space = _seed_search_space(
        top_candidates,
        family=family,
        overrides={
            'stop_values': [0.75, 1.0],
            'take_values': [3.0, 4.0],
            'hold_values': [8, 12],
            'activity_values': [1.0, 1.15, 1.3],
        },
    )
    return {
        'hypothesis_id': 'stress_margin_reframe',
        'source_blockers': ['stress_non_positive'],
        'premise': 'The strategy shape is too close to cost/slippage break-even under stress assumptions.',
        'intervention': 'Favor lower-turnover, higher-confirmation variants before sending any row downstream.',
        'why_now': 'stress_non_positive appears in the latest blocker surface.',
        'execution_boundary': RESEARCH_ONLY_BOUNDARY,
        'proposed_searches': [
            _make_search(
                f'stress-margin-{family}',
                [],
                search_space,
                'Search for variants with enough gross edge to survive the stress execution profile.',
            )
        ],
        'evidence_gate': [
            'Require positive stress average return before writing a promotable packet.',
            'Do not compensate by widening notional, symbols, or execution authority.',
        ],
    }


def generate_theory_slate(
    autoresearch_payload: dict[str, Any],
    *,
    symbols: list[str] | None = None,
    max_hypotheses: int = 5,
) -> dict[str, Any]:
    top_candidates = list(autoresearch_payload.get('top_candidates') or [])
    survivors = list(autoresearch_payload.get('survivors') or [])
    packet_paths = list(autoresearch_payload.get('packet_paths') or [])
    source_summary = {
        'top_candidate_count': len(top_candidates),
        'survivor_count': len(survivors),
        'packet_count': len(packet_paths),
        'top_candidate_ids': _candidate_ids(top_candidates),
    }
    if not top_candidates:
        return {
            'packet_type': 'fast_desk_theory_slate',
            'status': 'no_source_candidates',
            'source_summary': source_summary,
            'blocker_counts': {},
            'hypotheses': [],
            'recommended_next_action': 'run_autoresearch_first',
        }

    blocker_counts = _blocker_counts(top_candidates)
    symbols = symbols or _ordered_unique([
        symbol
        for candidate in top_candidates
        for symbol in (candidate.get('per_asset_avg_return_pct') or {}).keys()
    ]) or ['BTC-USD', 'ETH-USD', 'SOL-USD']

    hypotheses: list[dict[str, Any]] = []
    if blocker_counts.get('negative_asset_average'):
        hypotheses.append(_asset_specific_hypothesis(top_candidates, symbols))
    if blocker_counts.get('session_concentration_too_high'):
        hypotheses.append(_session_structure_hypothesis(top_candidates))
    if blocker_counts.get('stress_non_positive'):
        hypotheses.append(_stress_margin_hypothesis(top_candidates))

    hypotheses = hypotheses[:max_hypotheses]
    return {
        'packet_type': 'fast_desk_theory_slate',
        'status': 'ready' if hypotheses else 'no_actionable_theories',
        'source_summary': source_summary,
        'blocker_counts': blocker_counts,
        'hypotheses': hypotheses,
        'recommended_next_action': 'run_theory_searches_then_reenter_autoresearch_packet_shadow_gates' if hypotheses else 'continue_current_autoresearch',
    }


def run_theory_engine(autoresearch_artifact: str | Path, json_out: str | Path, symbols: list[str] | None = None) -> dict[str, Any]:
    artifact_path = Path(autoresearch_artifact)
    payload = json.loads(artifact_path.read_text(encoding='utf-8'))
    slate = generate_theory_slate(payload, symbols=symbols)
    out_path = Path(json_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(slate, indent=2), encoding='utf-8')
    return slate


def main() -> None:
    parser = argparse.ArgumentParser(description='Generate a fast-desk upstream theory slate from an autoresearch artifact.')
    parser.add_argument('--autoresearch-artifact', required=True)
    parser.add_argument('--json-out', required=True)
    parser.add_argument('--symbols', nargs='*')
    args = parser.parse_args()
    slate = run_theory_engine(args.autoresearch_artifact, args.json_out, symbols=args.symbols)
    print(json.dumps({
        'status': slate['status'],
        'hypothesis_count': len(slate['hypotheses']),
        'recommended_next_action': slate['recommended_next_action'],
    }, indent=2))


if __name__ == '__main__':
    main()
