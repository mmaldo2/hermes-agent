from trading.research_family_library import build_manifest_from_family
from trading.upstream_research_plateaus import (
    PLATEAU_PROMOTION_BOUNDARY,
    select_holdout_plateaus,
)
from trading.upstream_research_validation import HOLDOUT_FAIL_STATUS, HOLDOUT_PASS_STATUS


def _manifest(
    candidate_id,
    *,
    buffer=0.1,
    stop=1.0,
    take=3.0,
    hold=8,
    universe=None,
):
    return build_manifest_from_family(
        'breakout_activity',
        candidate_id=candidate_id,
        universe=universe or ['BTC-USD', 'ETH-USD'],
        session_policy={'name': 'us_extended', 'start_hour_utc': 13, 'end_hour_utc': 22, 'timezone': 'UTC'},
        generation_source={'type': 'test_fixture'},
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


def _candidate_summary(candidate_id, *, score=0.5, btc=0.006, eth=0.005, blockers=None):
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


def _validation(
    candidate_id,
    *,
    buffer=0.1,
    stop=1.0,
    take=3.0,
    hold=8,
    score=0.5,
    status=HOLDOUT_PASS_STATUS,
    btc=0.006,
    eth=0.005,
    blockers=None,
):
    blockers = blockers if blockers is not None else []
    return {
        'packet_type': 'fast_desk_holdout_validation',
        'status': status,
        'evaluation_stage': 'holdout',
        'promotion_boundary': 'holdout_validated_before_shadow',
        'candidate_id': candidate_id,
        'family': 'breakout_activity',
        'manifest': _manifest(candidate_id, buffer=buffer, stop=stop, take=take, hold=hold),
        'discovery_evaluation_summary': {
            'status': 'discovery_passed_requires_holdout',
            'score': score + 0.05,
            'candidate_id': candidate_id,
            'family': 'breakout_activity',
        },
        'candidate_summary': _candidate_summary(candidate_id, score=score, btc=btc, eth=eth, blockers=blockers),
        'score': score,
        'readiness_blockers': list(blockers),
        'rejection_reasons': list(blockers),
        'holdout_admissible': status == HOLDOUT_PASS_STATUS,
        'shadow_admissible': False,
        'requires_holdout': False,
    }


def _slate(validations):
    return {
        'packet_type': 'fast_desk_holdout_validation_slate',
        'status': 'ready',
        'promotion_boundary': 'holdout_validated_before_shadow',
        'validations': validations,
    }


def _by_id(payload, candidate_id):
    return next(item for item in payload['rankings'] if item['candidate_id'] == candidate_id)


def test_plateau_selector_ranks_stable_region_above_isolated_high_score(tmp_path):
    stable_center = _validation('stable-center', buffer=0.10, score=0.55)
    stable_low = _validation('stable-low-buffer', buffer=0.05, score=0.48)
    stable_high = _validation('stable-high-buffer', buffer=0.15, score=0.46)
    isolated = _validation('isolated-high-score', buffer=0.60, stop=2.5, take=6.0, hold=20, score=10.0)

    json_out = tmp_path / 'fast-desk-plateaus-latest.json'
    payload = select_holdout_plateaus(_slate([isolated, stable_low, stable_center, stable_high]), json_out=json_out)

    assert json_out.exists()
    assert payload['packet_type'] == 'fast_desk_plateau_selection'
    assert payload['promotion_boundary'] == PLATEAU_PROMOTION_BOUNDARY
    assert payload['rankings'][0]['candidate_id'] == 'stable-center'
    assert payload['rankings'][0]['plateau_admissible'] is True
    assert payload['selected_candidate_ids'][0] == 'stable-center'
    assert payload['stable_plateau_count'] == 3

    center = _by_id(payload, 'stable-center')
    assert center['plateau_status'] == 'stable_plateau'
    assert center['plateau_admissible'] is True
    assert center['passing_neighbor_count'] == 2
    assert center['passing_neighbor_candidate_ids'] == ['stable-low-buffer', 'stable-high-buffer']
    assert center['stability_summary']['parameter_stability'] == 'stable_neighborhood'

    isolated_row = _by_id(payload, 'isolated-high-score')
    assert isolated_row['plateau_status'] == 'isolated_point_winner'
    assert isolated_row['plateau_admissible'] is False
    assert isolated_row['passing_neighbor_count'] == 0
    assert 'isolated_point_winner' in isolated_row['rejection_reasons']


def test_plateau_selector_fails_closed_for_holdout_failed_candidates_and_failed_neighbors():
    center = _validation('center-with-failed-neighbor', buffer=0.10, score=0.60)
    failed_neighbor = _validation(
        'failed-neighbor',
        buffer=0.15,
        score=0.40,
        status=HOLDOUT_FAIL_STATUS,
        blockers=['stress_non_positive'],
    )

    payload = select_holdout_plateaus(_slate([center, failed_neighbor]), min_passing_neighbors=1)

    center_row = _by_id(payload, 'center-with-failed-neighbor')
    assert center_row['plateau_status'] == 'weak_neighborhood'
    assert center_row['plateau_admissible'] is False
    assert center_row['failed_neighbor_candidate_ids'] == ['failed-neighbor']
    assert 'failed_neighbors_present' in center_row['rejection_reasons']

    failed_row = _by_id(payload, 'failed-neighbor')
    assert failed_row['plateau_status'] == 'holdout_not_passed'
    assert failed_row['plateau_admissible'] is False
    assert failed_row['recommended_next_action'] == 'reject_before_packet_builder'


def test_plateau_selector_treats_missing_comparable_parameters_as_non_local():
    center = _validation('missing-take-center', buffer=0.10, score=0.55)
    del center['manifest']['exit_template']['parameters']['take_profit_pct']
    far_take_low = _validation('far-take-low-buffer', buffer=0.05, take=10.0, score=0.48)
    far_take_high = _validation('far-take-high-buffer', buffer=0.15, take=10.0, score=0.46)

    payload = select_holdout_plateaus(_slate([center, far_take_low, far_take_high]), min_passing_neighbors=1)

    row = _by_id(payload, 'missing-take-center')
    assert row['plateau_status'] == 'isolated_point_winner'
    assert row['plateau_admissible'] is False
    assert row['passing_neighbor_count'] == 0


def test_plateau_selector_treats_session_hours_mismatch_as_non_local():
    center = _validation('session-center', buffer=0.10, score=0.55)
    neighbor = _validation('session-name-same-hours-different', buffer=0.15, score=0.50)
    neighbor['manifest']['session_policy']['start_hour_utc'] = 14

    payload = select_holdout_plateaus(_slate([center, neighbor]), min_passing_neighbors=1)

    row = _by_id(payload, 'session-center')
    assert row['plateau_status'] == 'isolated_point_winner'
    assert row['passing_neighbor_count'] == 0


def test_plateau_selector_rejects_invalid_holdout_slate_contract():
    payload = select_holdout_plateaus(
        {
            'packet_type': 'fast_desk_discovery_evaluation_slate',
            'status': 'ready',
            'promotion_boundary': 'discovery_only_requires_holdout_before_shadow',
            'validations': [_validation('stable-center')],
        }
    )

    assert payload['status'] == 'invalid_holdout_slate'
    assert payload['selected_candidate_ids'] == []
    assert payload['rankings'] == []
    assert payload['rejection_reasons'] == ['invalid_holdout_slate_contract']


def test_plateau_selector_preserves_sensitivity_and_discovery_holdout_context():
    center = _validation('stable-center', buffer=0.10, score=0.55, btc=0.008, eth=0.006)
    neighbor = _validation('stable-neighbor', buffer=0.15, score=0.50, btc=0.007, eth=0.005)

    payload = select_holdout_plateaus(_slate([center, neighbor]), min_passing_neighbors=1)
    row = _by_id(payload, 'stable-center')

    assert row['plateau_status'] == 'stable_plateau'
    assert row['sensitivity_summary']['max_neighbor_score_gap'] == 0.05
    assert row['sensitivity_summary']['neighbor_score_range'] == [0.5, 0.5]
    assert row['discovery_holdout_summary']['discovery_score'] == 0.60
    assert row['discovery_holdout_summary']['holdout_score'] == 0.55
    assert row['discovery_holdout_summary']['score_delta'] == -0.05
    assert row['cross_symbol_summary']['symbol_count'] == 2
    assert row['cross_symbol_summary']['min_holdout_avg_return_pct'] == 0.006
    assert row['shadow_admissible'] is False
    assert row['recommended_next_action'] == 'candidate_region_ready_for_packet_builder'
