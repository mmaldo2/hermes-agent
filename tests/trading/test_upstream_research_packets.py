import json

import pytest

from trading.research_family_library import build_manifest_from_family
from trading.upstream_research_packets import (
    UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY,
    build_upstream_research_packets,
)
from trading.upstream_research_plateaus import PLATEAU_PROMOTION_BOUNDARY
from trading.upstream_research_validation import HOLDOUT_PASS_STATUS, HOLDOUT_PROMOTION_BOUNDARY


def _manifest(candidate_id, *, buffer=0.1, stop=1.0, take=3.0, hold=8):
    return build_manifest_from_family(
        'breakout_activity',
        candidate_id=candidate_id,
        universe=['BTC-USD', 'ETH-USD'],
        session_policy={'name': 'us_extended', 'start_hour_utc': 13, 'end_hour_utc': 22, 'timezone': 'UTC'},
        generation_source={
            'type': 'blocker_mining',
            'source_artifact': 'fast-desk-autoresearch-latest.json',
            'source_blockers': ['negative_asset_average'],
        },
        parent_candidate_ids=['blocked-parent-1'],
        entry_parameters={
            'compression_threshold_pct': 1.5,
            'breakout_buffer_pct': buffer,
            'breakout_lookback_bars': 6,
            'compression_lookback_bars': 6,
            'trend_lookback_bars': 12,
            'activity_ratio_threshold': 1.0,
        },
        exit_parameters={
            'stop_loss_pct': stop,
            'take_profit_pct': take,
            'max_holding_bars': hold,
            'exit_on_trend_break': True,
        },
        risk_envelope={
            'max_notional_usd': 50.0,
            'max_open_positions': 1,
            'execution_profile': 'research_only_no_execution',
        },
    )


def _candidate_summary(candidate_id, *, score=0.55, btc=0.008, eth=0.006, blockers=None):
    blockers = blockers if blockers is not None else []
    return {
        'candidate_id': candidate_id,
        'family': 'breakout_activity',
        'score': score,
        'avg_net_return_pct': (btc + eth) / 2,
        'stress_avg_net_return_pct': min(btc, eth) / 2,
        'total_trades': 42,
        'readiness_blockers': list(blockers),
        'baseline_summary': {
            'avg_net_return_pct': (btc + eth) / 2,
            'total_trades': 42,
            'per_asset_avg_return_pct': {'BTC-USD': btc, 'ETH-USD': eth},
            'per_asset_trade_count': {'BTC-USD': 22, 'ETH-USD': 20},
            'session_trade_counts': {'us_extended': 34, 'off_hours': 8},
            'regime_counts': {'trend': 25, 'compressed': 17},
            'session_concentration': 0.809524,
            'dominant_regime_share': 0.595238,
        },
        'stress_summary': {
            'avg_net_return_pct': min(btc, eth) / 2,
            'total_trades': 42,
            'per_asset_avg_return_pct': {'BTC-USD': btc / 2, 'ETH-USD': eth / 2},
            'per_asset_trade_count': {'BTC-USD': 22, 'ETH-USD': 20},
            'session_trade_counts': {'us_extended': 34, 'off_hours': 8},
            'regime_counts': {'trend': 25, 'compressed': 17},
        },
    }


def _validation(candidate_id, *, buffer=0.1, score=0.55, blockers=None, holdout_admissible=True):
    blockers = blockers if blockers is not None else []
    return {
        'packet_type': 'fast_desk_holdout_validation',
        'status': HOLDOUT_PASS_STATUS if holdout_admissible else 'holdout_failed',
        'evaluation_stage': 'holdout',
        'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
        'candidate_id': candidate_id,
        'family': 'breakout_activity',
        'manifest': _manifest(candidate_id, buffer=buffer),
        'discovery_evaluation_summary': {
            'packet_type': 'fast_desk_discovery_evaluation',
            'status': 'discovery_passed_requires_holdout',
            'candidate_id': candidate_id,
            'family': 'breakout_activity',
            'score': score + 0.05,
            'source_autoresearch_artifact': '/tmp/discovery-autoresearch.json',
            'rejection_reasons': [],
            'requires_holdout': True,
            'shadow_admissible': False,
            'discovery_window': {'stage': 'discovery', 'interval': '1h', 'period': '60d', 'bar_fraction_start': 0.0, 'bar_fraction_end': 0.67},
        },
        'window_plan': {'packet_type': 'fast_desk_research_window_plan'},
        'holdout_window': {'stage': 'holdout', 'interval': '1h', 'period': '60d', 'bar_fraction_start': 0.67, 'bar_fraction_end': 1.0},
        'source_autoresearch_artifact': '/tmp/holdout-autoresearch.json',
        'candidate_summary': _candidate_summary(candidate_id, score=score, blockers=blockers),
        'score': score,
        'readiness_blockers': list(blockers),
        'rejection_reasons': list(blockers),
        'holdout_admissible': holdout_admissible,
        'shadow_admissible': False,
        'requires_holdout': False,
    }


def _holdout_slate(validations):
    return {
        'packet_type': 'fast_desk_holdout_validation_slate',
        'status': 'ready',
        'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
        'validations': validations,
    }


def _plateau_row(candidate_id, *, plateau_admissible=True, neighbor_ids=None, score=0.80):
    return {
        'candidate_id': candidate_id,
        'family': 'breakout_activity',
        'source_holdout_status': HOLDOUT_PASS_STATUS,
        'plateau_status': 'stable_plateau' if plateau_admissible else 'isolated_point_winner',
        'plateau_admissible': plateau_admissible,
        'shadow_admissible': False,
        'holdout_score': 0.55,
        'plateau_score': score,
        'neighbor_candidate_ids': neighbor_ids or [],
        'passing_neighbor_candidate_ids': neighbor_ids or [],
        'failed_neighbor_candidate_ids': [],
        'passing_neighbor_count': len(neighbor_ids or []),
        'failed_neighbor_count': 0,
        'rejection_reasons': [] if plateau_admissible else ['isolated_point_winner'],
        'stability_summary': {'parameter_stability': 'stable_neighborhood' if plateau_admissible else 'isolated_point_winner'},
        'sensitivity_summary': {'max_neighbor_score_gap': 0.05},
        'discovery_holdout_summary': {'discovery_score': 0.60, 'holdout_score': 0.55, 'score_delta': -0.05},
        'cross_symbol_summary': {'symbol_count': 2, 'symbols': ['BTC-USD', 'ETH-USD'], 'dispersion': 0.001},
        'recommended_next_action': 'candidate_region_ready_for_packet_builder' if plateau_admissible else 'reject_before_packet_builder',
    }


def _plateau_selection(rows, selected_candidate_ids):
    return {
        'packet_type': 'fast_desk_plateau_selection',
        'status': 'ready',
        'promotion_boundary': PLATEAU_PROMOTION_BOUNDARY,
        'selected_candidate_ids': selected_candidate_ids,
        'selection_rule': 'selected_candidate_ids_only_plateau_admissible_ranked_before_non_admissible_rows',
        'rankings': rows,
        'recommended_next_action': 'build_packets_for_stable_plateaus' if selected_candidate_ids else 'no_stable_plateaus_for_packet_builder',
    }


def test_packet_builder_consumes_selected_candidate_ids_not_rankings_zero(tmp_path):
    selected = _validation('selected-stable', buffer=0.10)
    unselected_top_rank = _validation('unselected-top-rank', buffer=0.60)
    plateau = _plateau_selection(
        [
            _plateau_row('unselected-top-rank', plateau_admissible=False, score=99.0),
            _plateau_row('selected-stable', plateau_admissible=True, neighbor_ids=['selected-neighbor'], score=0.80),
        ],
        selected_candidate_ids=['selected-stable'],
    )

    payload = build_upstream_research_packets(
        _holdout_slate([unselected_top_rank, selected]),
        plateau,
        packet_root=tmp_path / 'packets',
        json_out=tmp_path / 'fast-desk-upstream-packets-latest.json',
    )

    assert payload['packet_type'] == 'fast_desk_upstream_research_packet_slate'
    assert payload['status'] == 'ready'
    assert payload['selected_candidate_ids'] == ['selected-stable']
    assert payload['built_candidate_ids'] == ['selected-stable']
    assert payload['packet_count'] == 1
    assert len(payload['packet_paths']) == 1
    assert not (tmp_path / 'packets' / 'unselected-top-rank.json').exists()
    packet = json.loads((tmp_path / 'packets' / 'selected-stable.json').read_text(encoding='utf-8'))
    assert packet['candidate_id'] == 'selected-stable'


def test_packet_contains_required_theory_holdout_stability_and_expected_shadow_fields(tmp_path):
    validation = _validation('selected-stable', buffer=0.10)
    plateau = _plateau_selection(
        [_plateau_row('selected-stable', plateau_admissible=True, neighbor_ids=['selected-neighbor'], score=0.80)],
        selected_candidate_ids=['selected-stable'],
    )

    payload = build_upstream_research_packets(_holdout_slate([validation]), plateau, packet_root=tmp_path / 'packets')
    packet = json.loads(payload['packet_paths'][0] and (tmp_path / 'packets' / 'selected-stable.json').read_text(encoding='utf-8'))

    assert packet['packet_type'] == 'fast_desk_upstream_research_packet'
    assert packet['packet_schema_version'] == 'fast_desk_upstream_research_packet_v1'
    assert packet['status'] == 'research_packet_built_requires_controller'
    assert packet['promotion_boundary'] == UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY
    assert packet['shadow_admissible'] is False
    assert packet['theory_statement'] == packet['manifest']['expected_edge_statement']
    assert packet['invalidation_rule'] == packet['manifest']['invalidation_rule']
    assert packet['frozen_parameters']['candidate_id'] == 'selected-stable'
    assert packet['frozen_parameters']['family'] == 'breakout_activity'
    assert packet['frozen_parameters']['activity_ratio_threshold'] == 1.0
    assert packet['discovery_window_summary']['status'] == 'discovery_passed_requires_holdout'
    assert packet['holdout_window_summary']['status'] == HOLDOUT_PASS_STATUS
    assert packet['stability_summary']['plateau_status'] == 'stable_plateau'
    assert packet['neighbor_candidate_ids'] == ['selected-neighbor']
    assert packet['expected_shadow_behavior']['expected_trade_frequency']['holdout_total_trades'] == 42
    assert packet['expected_shadow_behavior']['expected_symbol_contribution']['per_asset_trade_count']['BTC-USD'] == 22
    assert packet['expected_shadow_behavior']['expected_session_distribution']['session_trade_counts']['us_extended'] == 34
    assert packet['expected_shadow_behavior']['expected_regime_exposure']['regime_counts']['trend'] == 25
    assert packet['recommended_next_action'] == 'review_research_packet_then_controller_decides_shadow_admission'


def test_packet_builder_fails_closed_on_invalid_plateau_contract(tmp_path):
    payload = build_upstream_research_packets(
        _holdout_slate([_validation('selected-stable')]),
        {
            'packet_type': 'fast_desk_plateau_selection',
            'status': 'ready',
            'promotion_boundary': 'wrong_boundary',
            'selected_candidate_ids': ['selected-stable'],
            'rankings': [_plateau_row('selected-stable')],
        },
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'invalid_plateau_selection'
    assert payload['packet_count'] == 0
    assert payload['packet_paths'] == []
    assert payload['rejection_reasons'] == ['invalid_plateau_selection_contract']
    assert not (tmp_path / 'packets' / 'selected-stable.json').exists()


def test_packet_builder_requires_packet_root_before_reporting_ready():
    payload = build_upstream_research_packets(
        _holdout_slate([_validation('selected-stable')]),
        _plateau_selection([_plateau_row('selected-stable')], selected_candidate_ids=['selected-stable']),
    )

    assert payload['status'] == 'invalid_packet_root'
    assert payload['packet_count'] == 0
    assert payload['packet_paths'] == []
    assert payload['rejection_reasons'] == ['packet_root_required_for_artifact_emission']


def test_packet_builder_rejects_unsafe_candidate_id_without_writing_outside_root(tmp_path):
    unsafe_candidate_id = '../escape-shadow-registry'
    validation = _validation('selected-stable')
    validation['candidate_id'] = unsafe_candidate_id
    validation['manifest']['candidate_id'] = unsafe_candidate_id
    validation['candidate_summary']['candidate_id'] = unsafe_candidate_id
    plateau = _plateau_selection(
        [_plateau_row(unsafe_candidate_id, plateau_admissible=True)],
        selected_candidate_ids=[unsafe_candidate_id],
    )

    payload = build_upstream_research_packets(_holdout_slate([validation]), plateau, packet_root=tmp_path / 'packets')

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert payload['rejected_candidate_ids'] == [unsafe_candidate_id]
    assert payload['candidate_results'][0]['rejection_reasons'] == ['selected_candidate_id_unsafe_for_packet_path']
    assert not (tmp_path / 'escape-shadow-registry.json').exists()


def test_packet_builder_rejects_malformed_contracts_and_duplicates(tmp_path):
    invalid_plateau = {
        'packet_type': 'fast_desk_plateau_selection',
        'status': 'ready',
        'promotion_boundary': PLATEAU_PROMOTION_BOUNDARY,
        'selected_candidate_ids': ['selected-stable'],
    }
    invalid_payload = build_upstream_research_packets(_holdout_slate([_validation('selected-stable')]), invalid_plateau, packet_root=tmp_path / 'packets')
    assert invalid_payload['status'] == 'invalid_plateau_selection'
    assert invalid_payload['rejection_reasons'] == ['invalid_plateau_selection_contract']

    duplicate_payload = build_upstream_research_packets(
        _holdout_slate([_validation('selected-stable')]),
        _plateau_selection(
            [_plateau_row('selected-stable')],
            selected_candidate_ids=['selected-stable', 'selected-stable'],
        ),
        packet_root=tmp_path / 'packets',
    )
    assert duplicate_payload['status'] == 'invalid_plateau_selection'
    assert duplicate_payload['rejection_reasons'] == ['duplicate_selected_candidate_ids']


@pytest.mark.parametrize('malformed_selected_candidate_ids', [123, [object()], [{'not-json-safe'}]])
def test_packet_builder_returns_invalid_slate_for_malformed_selected_candidate_ids(tmp_path, malformed_selected_candidate_ids):
    plateau = {
        'packet_type': 'fast_desk_plateau_selection',
        'status': 'ready',
        'promotion_boundary': PLATEAU_PROMOTION_BOUNDARY,
        'selected_candidate_ids': malformed_selected_candidate_ids,
        'rankings': [_plateau_row('selected-stable')],
    }

    payload = build_upstream_research_packets(_holdout_slate([_validation('selected-stable')]), plateau, packet_root=tmp_path / 'packets')

    assert payload['status'] == 'invalid_plateau_selection'
    assert payload['selected_candidate_ids'] == []
    assert payload['packet_count'] == 0
    assert payload['rejection_reasons'] == ['invalid_plateau_selection_contract']


def test_packet_builder_rejects_family_gaps_and_forged_shadow_admission(tmp_path):
    validation = _validation('selected-stable')
    validation['family'] = ''
    validation['shadow_admissible'] = True

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('selected-stable')], selected_candidate_ids=['selected-stable']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    reasons = payload['candidate_results'][0]['rejection_reasons']
    assert 'selected_candidate_holdout_attempted_shadow_admission' in reasons
    assert 'selected_candidate_family_missing' in reasons


@pytest.mark.parametrize(
    ('field_name', 'reason'),
    [
        ('manifest', 'selected_candidate_manifest_malformed'),
        ('candidate_summary', 'selected_candidate_summary_malformed'),
        ('discovery_evaluation_summary', 'selected_candidate_discovery_summary_malformed'),
    ],
)
def test_packet_builder_rejects_malformed_nested_selected_validation_contracts(tmp_path, field_name, reason):
    validation = _validation('malformed-selected')
    validation[field_name] = 'not-a-dict'

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('malformed-selected')], selected_candidate_ids=['malformed-selected']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert payload['packet_paths'] == []
    assert reason in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'packets' / 'malformed-selected.json').exists()


@pytest.mark.parametrize(
    ('surface_name', 'reason'),
    [
        ('holdout', 'selected_candidate_holdout_attempted_shadow_admission'),
        ('plateau', 'selected_candidate_plateau_attempted_shadow_admission'),
        ('discovery', 'selected_candidate_discovery_attempted_shadow_admission'),
    ],
)
def test_packet_builder_rejects_non_false_shadow_admission_values(tmp_path, surface_name, reason):
    validation = _validation('truthy-shadow')
    plateau_row = _plateau_row('truthy-shadow')
    if surface_name == 'holdout':
        validation['shadow_admissible'] = 'true'
    elif surface_name == 'plateau':
        plateau_row['shadow_admissible'] = 'true'
    elif surface_name == 'discovery':
        validation['discovery_evaluation_summary']['shadow_admissible'] = 'true'

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([plateau_row], selected_candidate_ids=['truthy-shadow']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert reason in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_forged_shadow_admission_in_plateau_or_discovery(tmp_path):
    plateau_shadow = _plateau_row('plateau-forged-shadow')
    plateau_shadow['shadow_admissible'] = True
    plateau_payload = build_upstream_research_packets(
        _holdout_slate([_validation('plateau-forged-shadow')]),
        _plateau_selection([plateau_shadow], selected_candidate_ids=['plateau-forged-shadow']),
        packet_root=tmp_path / 'packets',
    )
    assert plateau_payload['status'] == 'blocked'
    assert plateau_payload['packet_count'] == 0
    assert 'selected_candidate_plateau_attempted_shadow_admission' in plateau_payload['candidate_results'][0]['rejection_reasons']

    discovery_forged = _validation('discovery-forged-shadow')
    discovery_forged['discovery_evaluation_summary']['shadow_admissible'] = True
    discovery_payload = build_upstream_research_packets(
        _holdout_slate([discovery_forged]),
        _plateau_selection([_plateau_row('discovery-forged-shadow')], selected_candidate_ids=['discovery-forged-shadow']),
        packet_root=tmp_path / 'packets',
    )
    assert discovery_payload['status'] == 'blocked'
    assert discovery_payload['packet_count'] == 0
    assert 'selected_candidate_discovery_attempted_shadow_admission' in discovery_payload['candidate_results'][0]['rejection_reasons']


def test_packet_omits_sizing_and_runtime_authority_fields(tmp_path):
    validation = _validation('no-sizing')

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('no-sizing')], selected_candidate_ids=['no-sizing']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'ready'
    packet = json.loads((tmp_path / 'packets' / 'no-sizing.json').read_text(encoding='utf-8'))
    assert 'position_size_notional_usd' not in packet['frozen_parameters']
    assert 'risk_envelope' not in packet['manifest']
    serialized_packet = json.dumps(packet).lower()
    assert 'order_urgency' not in serialized_packet
    assert 'live_order_authority' not in serialized_packet


def test_packet_builder_rejects_forbidden_nested_authority_fields(tmp_path):
    validation = _validation('forged-authority')
    validation['manifest']['live_order_authority'] = True
    validation['manifest']['shadow_admissible'] = True
    validation['candidate_summary']['order_urgency'] = 'immediate'
    validation['candidate_summary']['shadow_admissible'] = True

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('forged-authority')], selected_candidate_ids=['forged-authority']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    reasons = payload['candidate_results'][0]['rejection_reasons']
    assert 'selected_candidate_contains_forbidden_authority_field' in reasons
    assert not (tmp_path / 'packets' / 'forged-authority.json').exists()


@pytest.mark.parametrize(
    ('mutator', 'reason'),
    [
        (lambda validation: validation.update({'holdout_window': 'not-a-dict'}), 'selected_candidate_holdout_window_malformed'),
        (
            lambda validation: validation['discovery_evaluation_summary'].update({'rejection_reasons': 123}),
            'selected_candidate_discovery_summary_malformed',
        ),
        (
            lambda validation: validation['candidate_summary']['baseline_summary'].update({'per_asset_avg_return_pct': 123}),
            'selected_candidate_summary_malformed',
        ),
        (lambda validation: validation['manifest'].update({'metadata': {'json_unsafe': object()}}), 'selected_candidate_not_json_serializable'),
        (lambda validation: validation.update({'source_autoresearch_artifact': {'path': 'holdout.json'}}), 'selected_candidate_source_artifact_malformed'),
        (
            lambda validation: validation['discovery_evaluation_summary'].update({'source_autoresearch_artifact': {'path': 'discovery.json'}}),
            'selected_candidate_discovery_summary_malformed',
        ),
    ],
)
def test_packet_builder_rejects_residual_malformed_nested_inputs_without_crashing(tmp_path, mutator, reason):
    validation = _validation('residual-malformed')
    mutator(validation)

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('residual-malformed')], selected_candidate_ids=['residual-malformed']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert reason in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'packets' / 'residual-malformed.json').exists()


def test_packet_builder_rejects_discovery_identity_and_family_mismatch(tmp_path):
    validation = _validation('discovery-mismatch')
    validation['discovery_evaluation_summary']['candidate_id'] = 'other-candidate'
    validation['discovery_evaluation_summary']['family'] = ''

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('discovery-mismatch')], selected_candidate_ids=['discovery-mismatch']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    reasons = payload['candidate_results'][0]['rejection_reasons']
    assert 'selected_candidate_discovery_id_mismatch' in reasons
    assert 'selected_candidate_discovery_family_missing' in reasons


@pytest.mark.parametrize('nonfinite_value', [float('nan'), float('inf'), -float('inf')])
def test_packet_builder_rejects_nonfinite_json_values(tmp_path, nonfinite_value):
    validation = _validation('nonfinite-json')
    validation['candidate_summary']['avg_net_return_pct'] = nonfinite_value

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('nonfinite-json')], selected_candidate_ids=['nonfinite-json']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_not_json_serializable' in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'packets' / 'nonfinite-json.json').exists()


def test_packet_builder_rejects_unhashable_top_level_status_without_crashing(tmp_path):
    invalid_holdout_payload = build_upstream_research_packets(
        {
            'packet_type': 'fast_desk_holdout_validation_slate',
            'status': {},
            'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
            'validations': [],
        },
        _plateau_selection([], selected_candidate_ids=[]),
        packet_root=tmp_path / 'packets',
    )
    assert invalid_holdout_payload['status'] == 'invalid_holdout_slate'

    invalid_plateau = _plateau_selection([], selected_candidate_ids=[])
    invalid_plateau['status'] = {}
    invalid_plateau_payload = build_upstream_research_packets(
        _holdout_slate([]),
        invalid_plateau,
        packet_root=tmp_path / 'packets',
    )
    assert invalid_plateau_payload['status'] == 'invalid_plateau_selection'


def test_packet_builder_rejects_camelcase_authority_and_sizing_fields(tmp_path):
    validation = _validation('camel-authority')
    validation['candidate_summary']['liveOrderAuthority'] = 'yes'
    validation['candidate_summary']['orderInstruction'] = 'buy-now'
    validation['candidate_summary']['positionSizeNotionalUsd'] = 5000
    validation['manifest']['entry_template']['parameters']['positionSizeNotionalUsd'] = 5000

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('camel-authority')], selected_candidate_ids=['camel-authority']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_prefixed_suffixed_authority_keys(tmp_path):
    validation = _validation('prefixed-authority')
    validation['candidate_summary']['executionAuthorityGranted'] = True
    validation['candidate_summary']['broker_order_instruction'] = 'buy-now'
    validation['candidate_summary']['liveTradingEnabled'] = True
    validation['candidate_summary']['live_enabled'] = True

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('prefixed-authority')], selected_candidate_ids=['prefixed-authority']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_cyclic_json_unsafe_values_without_recursing(tmp_path):
    validation = _validation('cyclic-json')
    cyclic = {}
    cyclic['self'] = cyclic
    validation['candidate_summary']['metadata'] = cyclic

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('cyclic-json')], selected_candidate_ids=['cyclic-json']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_not_json_serializable' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_top_level_holdout_authority_fields(tmp_path):
    validation = _validation('top-holdout-authority')
    validation['shadowAdmissible'] = True
    validation['liveOrderAuthority'] = True
    validation['executionAuthorityGranted'] = True

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('top-holdout-authority')], selected_candidate_ids=['top-holdout-authority']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_target_regime_exposure_sizing_fields(tmp_path):
    validation = _validation('target-exposure')
    validation['candidate_summary']['target_regime_exposure'] = {'trend': 1.0}

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('target-exposure')], selected_candidate_ids=['target-exposure']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_freeform_sizing_quantity_fields(tmp_path):
    validation = _validation('quantity-sizing')
    validation['candidate_summary']['target_position_quantity'] = 10
    validation['candidate_summary']['allocationPct'] = 0.5

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('quantity-sizing')], selected_candidate_ids=['quantity-sizing']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_semantic_execution_and_budget_fields(tmp_path):
    validation = _validation('semantic-authority')
    validation['candidate_summary']['trading_enabled'] = True
    validation['candidate_summary']['submit_trade'] = True
    validation['candidate_summary']['route_to_exchange'] = 'coinbase'
    validation['candidate_summary']['trade_budget_usd'] = 1000
    validation['candidate_summary']['dollar_amount_usd'] = 1000

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('semantic-authority')], selected_candidate_ids=['semantic-authority']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_refuses_packet_symlink_escape(tmp_path):
    packet_root = tmp_path / 'packets'
    packet_root.mkdir()
    outside = tmp_path / 'outside-live-config.yaml'
    outside.write_text('preserve-me', encoding='utf-8')
    symlink_path = packet_root / 'symlink-escape.json'
    try:
        symlink_path.symlink_to(outside)
    except OSError:
        pytest.skip('symlink creation unavailable')

    payload = build_upstream_research_packets(
        _holdout_slate([_validation('symlink-escape')]),
        _plateau_selection([_plateau_row('symlink-escape')], selected_candidate_ids=['symlink-escape']),
        packet_root=packet_root,
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert payload['candidate_results'][0]['rejection_reasons'] == ['packet_path_symlink_not_allowed']
    assert outside.read_text(encoding='utf-8') == 'preserve-me'


def test_packet_builder_refuses_dangling_packet_symlink_escape(tmp_path):
    packet_root = tmp_path / 'packets'
    packet_root.mkdir()
    outside = tmp_path / 'dangling-live-config.yaml'
    symlink_path = packet_root / 'dangling-symlink.json'
    try:
        symlink_path.symlink_to(outside)
    except OSError:
        pytest.skip('symlink creation unavailable')

    payload = build_upstream_research_packets(
        _holdout_slate([_validation('dangling-symlink')]),
        _plateau_selection([_plateau_row('dangling-symlink')], selected_candidate_ids=['dangling-symlink']),
        packet_root=packet_root,
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert payload['candidate_results'][0]['rejection_reasons'] == ['packet_path_symlink_not_allowed']
    assert not outside.exists()


def test_packet_builder_rejects_remaining_semantic_sizing_aliases(tmp_path):
    validation = _validation('semantic-gap')
    validation['candidate_summary']['go_live'] = True
    validation['candidate_summary']['execute_now'] = True
    validation['candidate_summary']['place_trade'] = True
    validation['candidate_summary']['target_size_pct'] = 0.5
    validation['candidate_summary']['alloc_pct'] = 0.5
    validation['candidate_summary']['size_usd'] = 500

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('semantic-gap')], selected_candidate_ids=['semantic-gap']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_projects_candidate_summary_to_allowlisted_research_fields(tmp_path):
    validation = _validation('project-summary')
    validation['candidate_summary']['benign_notes'] = 'operator should not receive free-form summary spillover'

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('project-summary')], selected_candidate_ids=['project-summary']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'ready'
    packet = json.loads((tmp_path / 'packets' / 'project-summary.json').read_text(encoding='utf-8'))
    assert 'benign_notes' not in packet['candidate_summary']
    assert packet['candidate_summary']['candidate_id'] == 'project-summary'
    assert packet['candidate_summary']['baseline_summary']['total_trades'] == 42


def test_packet_builder_rejects_holdout_surface_authority_fields(tmp_path):
    validation = _validation('holdout-authority')
    validation['holdout_window']['shadow_admissible'] = True
    validation['holdout_window']['live_order_authority'] = True
    validation['source_autoresearch_artifact'] = {'live_order_authority': True}

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('holdout-authority')], selected_candidate_ids=['holdout-authority']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'packets' / 'holdout-authority.json').exists()


def test_packet_builder_invalid_slate_redacts_authority_shaped_source_fields(tmp_path):
    payload = build_upstream_research_packets(
        {
            'packet_type': {'live_order_authority': True},
            'status': 'ready',
            'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
            'validations': [],
        },
        _plateau_selection([], selected_candidate_ids=[]),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'invalid_holdout_slate'
    assert payload['source_holdout_packet_type'] == '[redacted_forbidden_authority_field]'


def test_packet_builder_rejects_runtime_path_fields_that_would_be_emitted(tmp_path):
    validation = _validation('forged-runtime-path')
    validation['candidate_summary']['live_config_path'] = '/tmp/live.yaml'
    plateau_row = _plateau_row('forged-runtime-path')
    plateau_row['stability_summary']['shadow_registry_path'] = '/tmp/shadow.yaml'

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([plateau_row], selected_candidate_ids=['forged-runtime-path']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']


def test_packet_builder_rejects_plateau_nested_authority_leakage(tmp_path):
    plateau_row = _plateau_row('plateau-authority')
    plateau_row['stability_summary']['live_order_authority'] = True
    plateau_row['sensitivity_summary']['order_urgency'] = 'immediate'

    payload = build_upstream_research_packets(
        _holdout_slate([_validation('plateau-authority')]),
        _plateau_selection([plateau_row], selected_candidate_ids=['plateau-authority']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'packets' / 'plateau-authority.json').exists()


def test_packet_builder_rejects_sizing_fields_that_would_be_emitted(tmp_path):
    validation = _validation('forged-sizing')
    validation['manifest']['entry_template']['parameters']['position_size_notional_usd'] = 5000
    validation['candidate_summary']['position_size_notional_usd'] = 5000

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([_plateau_row('forged-sizing')], selected_candidate_ids=['forged-sizing']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert 'selected_candidate_contains_forbidden_authority_field' in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'packets' / 'forged-sizing.json').exists()


@pytest.mark.parametrize(
    ('mutator', 'reason'),
    [
        (lambda validation, plateau: validation['manifest'].update({'parent_candidate_ids': 123}), 'selected_candidate_parent_ids_malformed'),
        (lambda validation, plateau: plateau.update({'neighbor_candidate_ids': 123}), 'selected_candidate_plateau_neighbors_malformed'),
    ],
)
def test_packet_builder_rejects_malformed_iterable_fields_without_crashing(tmp_path, mutator, reason):
    validation = _validation('bad-iterables')
    plateau_row = _plateau_row('bad-iterables')
    mutator(validation, plateau_row)

    payload = build_upstream_research_packets(
        _holdout_slate([validation]),
        _plateau_selection([plateau_row], selected_candidate_ids=['bad-iterables']),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert reason in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'packets' / 'bad-iterables.json').exists()


def test_packet_builder_invalid_slate_reports_json_unsafe_source_fields_without_crashing(tmp_path):
    payload = build_upstream_research_packets(
        {
            'packet_type': object(),
            'status': 'ready',
            'promotion_boundary': HOLDOUT_PROMOTION_BOUNDARY,
            'validations': [],
        },
        _plateau_selection([], selected_candidate_ids=[]),
        packet_root=tmp_path / 'packets',
    )

    assert payload['status'] == 'invalid_holdout_slate'
    assert payload['packet_count'] == 0
    assert payload['source_holdout_packet_type'] == '[non_json_serializable]'


def test_packet_builder_rejects_selected_id_missing_from_holdout_or_not_plateau_admissible(tmp_path):
    plateau = _plateau_selection(
        [
            _plateau_row('missing-holdout', plateau_admissible=True),
            _plateau_row('not-admissible', plateau_admissible=False),
        ],
        selected_candidate_ids=['missing-holdout', 'not-admissible'],
    )

    payload = build_upstream_research_packets(
        _holdout_slate([_validation('not-admissible')]),
        plateau,
        packet_root=tmp_path / 'packets',
        json_out=tmp_path / 'latest.json',
    )

    assert payload['status'] == 'blocked'
    assert payload['packet_count'] == 0
    assert payload['built_candidate_ids'] == []
    assert payload['rejected_candidate_ids'] == ['missing-holdout', 'not-admissible']
    reasons = {item['candidate_id']: item['rejection_reasons'] for item in payload['candidate_results']}
    assert 'selected_candidate_missing_from_holdout_validations' in reasons['missing-holdout']
    assert 'selected_candidate_not_plateau_admissible' in reasons['not-admissible']
    saved = json.loads((tmp_path / 'latest.json').read_text(encoding='utf-8'))
    assert saved['shadow_admissible_count'] == 0
