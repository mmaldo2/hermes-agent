import pytest

from trading.research_manifest import PROMOTION_BOUNDARY, validate_research_manifest
from trading.upstream_research_branching import blocker_counts_from_autoresearch, generate_branch_specs
from trading.upstream_research_factory import (
    generate_manifest_slate,
    generate_manifests_from_blockers,
    generate_manifests_from_templates,
    write_manifest_artifacts,
)


def _blocked_candidate(candidate_id, blockers, **overrides):
    candidate = {
        'candidate_id': candidate_id,
        'family': 'breakout_activity',
        'session_window_name': 'ny_open_focus',
        'session_start_hour_utc': 14,
        'session_end_hour_utc': 18,
        'compression_threshold_pct': 1.5,
        'breakout_buffer_pct': 0.1,
        'stop_loss_pct': 1.5,
        'take_profit_pct': 3.0,
        'max_holding_bars': 8,
        'activity_ratio_threshold': 0.95,
        'breakout_lookback_bars': 6,
        'compression_lookback_bars': 6,
        'trend_lookback_bars': 12,
        'per_asset_avg_return_pct': {
            'BTC-USD': 0.008,
            'ETH-USD': -0.004,
            'SOL-USD': 0.003,
        },
        'readiness_blockers': list(blockers),
    }
    candidate.update(overrides)
    return candidate


def _payload():
    return {
        'top_candidates': [
            _blocked_candidate(
                'blocked-parent-1',
                ['negative_asset_average', 'session_concentration_too_high'],
            ),
            _blocked_candidate(
                'blocked-parent-2',
                ['negative_asset_average', 'stress_non_positive'],
                activity_ratio_threshold=1.0,
            ),
        ],
        'survivors': [],
        'packet_paths': ['packet-1.json', 'packet-2.json'],
    }


def test_template_factory_generates_valid_manifests_from_multiple_family_classes():
    manifests = generate_manifests_from_templates(
        families=['breakout_basic', 'relative_strength_continuation', 'event_shock_fade'],
        universe=['BTC-USD', 'ETH-USD', 'SOL-USD'],
        max_manifests=3,
    )

    assert [manifest['family'] for manifest in manifests] == [
        'breakout_basic',
        'relative_strength_continuation',
        'event_shock_fade',
    ]
    for manifest in manifests:
        normalized = validate_research_manifest(manifest)
        assert normalized['generation_source']['type'] == 'template_expansion'
        assert normalized['promotion_boundary'] == PROMOTION_BOUNDARY
        assert 'entrypoint' not in str(normalized)
        assert 'runtime_config_path' not in str(normalized)


def test_blocker_branching_turns_repeated_failures_into_bounded_branch_specs():
    counts = blocker_counts_from_autoresearch(_payload())
    specs = generate_branch_specs(_payload(), symbols=['BTC-USD', 'ETH-USD', 'SOL-USD'], max_specs=8)

    assert counts['negative_asset_average'] == 2
    assert counts['session_concentration_too_high'] == 1
    assert counts['stress_non_positive'] == 1
    assert len(specs) <= 8
    branch_ids = {spec['branch_id'] for spec in specs}
    assert 'asset-specific-btc-usd-breakout_activity' in branch_ids
    assert 'asset-specific-eth-usd-breakout_activity' in branch_ids
    assert 'leadership-gated-breakout_activity' in branch_ids
    assert 'session-structure-breakout_activity' in branch_ids
    assert 'stress-margin-breakout_activity' in branch_ids
    btc_spec = next(spec for spec in specs if spec['branch_id'] == 'asset-specific-btc-usd-breakout_activity')
    assert btc_spec['family'] == 'breakout_activity'
    assert btc_spec['universe'] == ['BTC-USD']
    assert btc_spec['generation_source']['type'] == 'blocker_mining'
    assert btc_spec['parent_candidate_ids'] == ['blocked-parent-1', 'blocked-parent-2']


def test_blocker_branching_deduplicates_and_slugifies_explicit_symbols():
    specs = generate_branch_specs(_payload(), symbols=['BTC-USD', 'BTC-USD', 'ETH/USD', ' '], max_specs=8)
    branch_ids = [spec['branch_id'] for spec in specs]

    assert branch_ids.count('asset-specific-btc-usd-breakout_activity') == 1
    assert 'asset-specific-eth-usd-breakout_activity' in branch_ids
    assert all('/' not in branch_id and ' ' not in branch_id for branch_id in branch_ids)


def test_write_manifest_artifacts_rejects_duplicate_candidate_ids(tmp_path):
    manifests = generate_manifests_from_templates(
        families=['breakout_basic'],
        universe=['BTC-USD'],
        max_manifests=1,
    )
    duplicate = dict(manifests[0])

    with pytest.raises(ValueError, match='duplicate candidate_id'):
        write_manifest_artifacts([manifests[0], duplicate], tmp_path)


def test_blocker_factory_returns_valid_research_only_manifests_with_lineage():
    manifests = generate_manifests_from_blockers(
        _payload(),
        symbols=['BTC-USD', 'ETH-USD', 'SOL-USD'],
        source_artifact='fast-desk-autoresearch-latest.json',
        max_manifests=6,
    )

    assert len(manifests) == 6
    candidate_ids = [manifest['candidate_id'] for manifest in manifests]
    assert len(candidate_ids) == len(set(candidate_ids))
    assert any(manifest['universe'] == ['BTC-USD'] for manifest in manifests)
    assert any(manifest['family'] == 'breakout_leadership' for manifest in manifests)
    assert any(manifest['session_policy']['name'] == 'us_extended' for manifest in manifests)
    for manifest in manifests:
        normalized = validate_research_manifest(manifest)
        assert normalized['generation_source']['type'] == 'blocker_mining'
        assert normalized['generation_source']['source_artifact'] == 'fast-desk-autoresearch-latest.json'
        assert normalized['parent_candidate_ids'] == ['blocked-parent-1', 'blocked-parent-2']
        assert normalized['promotion_boundary'] == PROMOTION_BOUNDARY
        assert 'entrypoint' not in str(normalized)
        assert 'live_config_path' not in str(normalized)


def test_manifest_slate_degrades_without_source_rows():
    slate = generate_manifest_slate(
        {'top_candidates': [], 'survivors': []},
        symbols=['BTC-USD'],
        source_artifact='empty-autoresearch.json',
        max_manifests=5,
    )

    assert slate['packet_type'] == 'fast_desk_upstream_research_manifest_slate'
    assert slate['status'] == 'no_source_candidates'
    assert slate['manifest_count'] == 0
    assert slate['manifests'] == []
    assert slate['source_summary']['source_artifact'] == 'empty-autoresearch.json'
