import pytest

from trading.research_family_library import (
    ResearchFamilyLibraryError,
    build_manifest_from_family,
    expand_family_templates,
    get_family_template,
    list_family_ids,
    list_family_templates,
)
from trading.research_manifest import ALLOWED_FAMILIES, PROMOTION_BOUNDARY, validate_research_manifest


ROADMAP_FAMILIES = {
    'breakout_basic',
    'breakout_activity',
    'breakout_leadership',
    'breakout_retest',
    'failed_breakout_reversion',
    'event_shock_fade',
    'relative_strength_continuation',
    'regime_gated_breakout',
}


def test_family_library_exposes_the_full_v1_roadmap_slate():
    family_ids = set(list_family_ids())

    assert family_ids == ROADMAP_FAMILIES
    assert family_ids == ALLOWED_FAMILIES
    for template in list_family_templates():
        assert template['family'] in ROADMAP_FAMILIES
        assert template['entry_template']['template_id']
        assert template['exit_template']['template_id']
        assert template['default_filters']
        assert template['regime_target']['label']
        assert template['expected_edge_statement']
        assert template['invalidation_rule']
        assert template['branch_axes']
        forbidden_keys = set(template) & {'python_code', 'entrypoint', 'runtime_config_path', 'live_config_path'}
        assert forbidden_keys == set()


def test_get_family_template_returns_a_copy_and_rejects_unknown_family():
    template = get_family_template('breakout_activity')
    template['entry_template']['parameters']['compression_threshold_pct'] = 99

    fresh = get_family_template('breakout_activity')
    assert fresh['entry_template']['parameters']['compression_threshold_pct'] != 99

    with pytest.raises(ResearchFamilyLibraryError, match='unknown research family'):
        get_family_template('unknown_family')


def test_build_manifest_from_family_returns_valid_research_only_manifest():
    manifest = build_manifest_from_family(
        'relative_strength_continuation',
        candidate_id='rs-continuation-btc-eth-001',
        universe=['BTC-USD', 'ETH-USD'],
        session_policy={'name': 'us_overlap', 'start_hour_utc': 13, 'end_hour_utc': 20, 'timezone': 'UTC'},
        generation_source={'type': 'template_expansion', 'source': 'unit-test'},
        parent_candidate_ids=['blocked-parent-1'],
        entry_parameters={'relative_strength_lookback_bars': 12},
        exit_parameters={'max_holding_bars': 10},
    )

    normalized = validate_research_manifest(manifest)
    assert normalized['candidate_id'] == 'rs-continuation-btc-eth-001'
    assert normalized['family'] == 'relative_strength_continuation'
    assert normalized['promotion_boundary'] == PROMOTION_BOUNDARY
    assert normalized['entry_template']['parameters']['relative_strength_lookback_bars'] == 12
    assert normalized['exit_template']['parameters']['max_holding_bars'] == 10
    assert normalized['generation_source']['type'] == 'template_expansion'
    assert normalized['parent_candidate_ids'] == ['blocked-parent-1']
    assert 'entrypoint' not in str(normalized)
    assert 'runtime_config_path' not in str(normalized)


def test_expand_family_templates_generates_bounded_unique_valid_manifests():
    manifests = expand_family_templates(
        families=['breakout_activity', 'failed_breakout_reversion', 'event_shock_fade'],
        universe=['BTC-USD', 'ETH-USD', 'SOL-USD'],
        session_policies=[
            {'name': 'us_overlap', 'start_hour_utc': 13, 'end_hour_utc': 20, 'timezone': 'UTC'},
            {'name': 'ny_open_focus', 'start_hour_utc': 14, 'end_hour_utc': 18, 'timezone': 'UTC'},
        ],
        candidate_prefix='template-test',
        max_manifests=4,
    )

    assert len(manifests) == 4
    candidate_ids = [manifest['candidate_id'] for manifest in manifests]
    assert len(candidate_ids) == len(set(candidate_ids))
    assert {manifest['family'] for manifest in manifests} >= {'breakout_activity', 'failed_breakout_reversion'}
    for manifest in manifests:
        normalized = validate_research_manifest(manifest)
        assert normalized['generation_source']['type'] == 'template_expansion'
        assert normalized['promotion_boundary'] == PROMOTION_BOUNDARY


def test_expand_family_templates_respects_empty_family_or_session_selections():
    assert expand_family_templates(families=[], universe=['BTC-USD'], max_manifests=4) == []
    assert expand_family_templates(
        families=['breakout_activity'],
        universe=['BTC-USD'],
        session_policies=[],
        max_manifests=4,
    ) == []


def test_every_family_template_builds_a_valid_manifest():
    for family in list_family_ids():
        manifest = build_manifest_from_family(
            family,
            candidate_id=f'valid-{family.replace("_", "-")}-001',
            universe=['BTC-USD'],
            generation_source={'type': 'unit_test'},
        )
        normalized = validate_research_manifest(manifest)
        assert normalized['family'] == family
        assert normalized['entry_template']['template_id'] == family
