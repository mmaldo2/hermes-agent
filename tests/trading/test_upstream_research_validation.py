from pathlib import Path

from trading.research_family_library import build_manifest_from_family
from trading.upstream_research_evaluator import DISCOVERY_PROMOTION_BOUNDARY
from trading.upstream_research_validation import (
    HOLDOUT_PROMOTION_BOUNDARY,
    validate_manifest_slate_holdout,
    validate_research_manifest_holdout,
)
from trading.upstream_research_windowing import (
    apply_bar_fraction_window,
    build_discovery_holdout_window_plan,
    discovery_window_from_plan,
)


def _breakout_manifest(candidate_id='asset-specific-btc-usd-breakout_activity', universe=None):
    return build_manifest_from_family(
        'breakout_activity',
        candidate_id=candidate_id,
        universe=universe or ['BTC-USD'],
        session_policy={'name': 'us_extended', 'start_hour_utc': 13, 'end_hour_utc': 22, 'timezone': 'UTC'},
        generation_source={
            'type': 'blocker_mining',
            'source_artifact': 'fast-desk-autoresearch-latest.json',
            'source_blockers': ['negative_asset_average'],
        },
        parent_candidate_ids=['blocked-parent-1'],
        entry_parameters={
            'compression_threshold_pct': 1.5,
            'breakout_buffer_pct': 0.1,
            'breakout_lookback_bars': 6,
            'compression_lookback_bars': 6,
            'trend_lookback_bars': 12,
            'activity_ratio_threshold': 1.0,
        },
        exit_parameters={
            'stop_loss_pct': 1.0,
            'take_profit_pct': 3.0,
            'max_holding_bars': 8,
            'exit_on_trend_break': True,
        },
        risk_envelope={
            'max_notional_usd': 50.0,
            'max_open_positions': 1,
            'execution_profile': 'research_only_no_execution',
        },
    )


def _candidate_summary(
    candidate_id='asset-specific-btc-usd-breakout_activity',
    blockers=None,
    avg=0.008,
    stress=0.002,
    window_stage='holdout',
    window_start=0.67,
    window_end=1.0,
):
    blockers = blockers if blockers is not None else []
    return {
        'candidate_id': candidate_id,
        'family': 'breakout_activity',
        'score': 0.42,
        'avg_net_return_pct': avg,
        'stress_avg_net_return_pct': stress,
        'total_trades': 31,
        'bar_window_start_fraction': window_start,
        'bar_window_end_fraction': window_end,
        'research_window_stage': window_stage,
        'readiness_blockers': list(blockers),
        'baseline_summary': {
            'avg_net_return_pct': avg,
            'total_trades': 31,
            'per_asset_avg_return_pct': {'BTC-USD': avg},
            'per_asset_trade_count': {'BTC-USD': 31},
            'session_trade_counts': {'us_extended': 24, 'off_hours': 7},
            'regime_counts': {'trend': 18, 'event_shock': 13},
            'session_concentration': 0.774194,
            'dominant_regime_share': 0.580645,
        },
        'stress_summary': {
            'avg_net_return_pct': stress,
            'total_trades': 31,
            'per_asset_avg_return_pct': {'BTC-USD': stress},
            'per_asset_trade_count': {'BTC-USD': 31},
            'session_trade_counts': {'us_extended': 24, 'off_hours': 7},
            'regime_counts': {'trend': 18, 'event_shock': 13},
        },
    }


def _discovery_evaluation(manifest=None, *, status='discovery_passed_requires_holdout', requires_holdout=True, include_window=True):
    manifest = manifest or _breakout_manifest()
    window_plan = build_discovery_holdout_window_plan()
    payload = {
        'packet_type': 'fast_desk_discovery_evaluation',
        'status': status,
        'evaluation_stage': 'discovery',
        'promotion_boundary': DISCOVERY_PROMOTION_BOUNDARY,
        'manifest': manifest,
        'candidate_id': manifest['candidate_id'],
        'family': manifest['family'],
        'source_autoresearch_artifact': '/tmp/discovery-autoresearch.json',
        'candidate_summary': _candidate_summary(
            manifest['candidate_id'],
            window_stage='discovery',
            window_start=0.0,
            window_end=0.67,
        ),
        'score': 0.42,
        'readiness_blockers': [],
        'rejection_reasons': [] if requires_holdout else ['stress_non_positive'],
        'shadow_admissible': False,
        'requires_holdout': requires_holdout,
    }
    if include_window:
        payload['window_plan'] = window_plan
        payload['discovery_window'] = discovery_window_from_plan(window_plan)
    return payload


def test_window_plan_defines_non_overlapping_research_only_discovery_and_holdout_surfaces():
    plan = build_discovery_holdout_window_plan(interval='1h', period='60d', discovery_fraction=0.67)

    discovery, holdout = plan['windows']
    assert plan['packet_type'] == 'fast_desk_research_window_plan'
    assert [window['stage'] for window in plan['windows']] == ['discovery', 'holdout']
    assert discovery['period'] == '60d'
    assert holdout['period'] == '60d'
    assert discovery['bar_fraction_start'] == 0.0
    assert discovery['bar_fraction_end'] == 0.67
    assert holdout['bar_fraction_start'] == 0.67
    assert holdout['bar_fraction_end'] == 1.0
    assert discovery['bar_fraction_end'] == holdout['bar_fraction_start']
    assert plan['promotion_boundary'] == 'window_plan_only_no_runtime_promotion'
    assert 'runtime_config_path' not in str(plan)
    assert 'live_config_path' not in str(plan)


def test_apply_bar_fraction_window_slices_chronological_rows_without_overlap():
    rows = list(range(10))

    discovery = apply_bar_fraction_window(rows, start_fraction=0.0, end_fraction=0.6)
    holdout = apply_bar_fraction_window(rows, start_fraction=0.6, end_fraction=1.0)

    assert discovery == [0, 1, 2, 3, 4, 5]
    assert holdout == [6, 7, 8, 9]
    assert set(discovery).isdisjoint(holdout)


def test_holdout_validation_runs_exact_candidate_after_discovery_pass_and_marks_holdout_admissible(tmp_path):
    calls = []

    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root='unexpected', packet_limit=10):
        calls.append(
            {
                'config_path': config_path,
                'json_out': json_out,
                'symbols': symbols,
                'interval': interval,
                'period': period,
                'search_space': search_space,
                'packet_root': packet_root,
                'packet_limit': packet_limit,
            }
        )
        Path(json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(json_out).write_text('{"top_candidates": []}', encoding='utf-8')
        return {'top_candidates': [_candidate_summary()], 'survivors': [_candidate_summary()]}

    json_out = tmp_path / 'fast-desk-holdout-latest.json'
    result = validate_research_manifest_holdout(
        _discovery_evaluation(),
        config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml',
        artifact_root=tmp_path / 'runs',
        json_out=json_out,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert len(calls) == 1
    assert calls[0]['symbols'] == ['BTC-USD']
    assert calls[0]['period'] == '60d'
    assert calls[0]['packet_root'] is None
    assert calls[0]['packet_limit'] == 0
    assert calls[0]['search_space']['candidate_id'] == 'asset-specific-btc-usd-breakout_activity'
    assert calls[0]['search_space']['bar_window_start_fraction'] == 0.67
    assert calls[0]['search_space']['bar_window_end_fraction'] == 1.0
    assert result['packet_type'] == 'fast_desk_holdout_validation'
    assert result['status'] == 'holdout_passed_requires_plateau'
    assert result['promotion_boundary'] == HOLDOUT_PROMOTION_BOUNDARY
    assert result['holdout_admissible'] is True
    assert result['shadow_admissible'] is False
    assert result['requires_holdout'] is False
    assert result['candidate_summary']['candidate_id'] == 'asset-specific-btc-usd-breakout_activity'
    assert result['holdout_window']['stage'] == 'holdout'
    assert result['discovery_evaluation_summary']['status'] == 'discovery_passed_requires_holdout'
    assert json_out.exists()


def test_holdout_validation_blocks_candidates_that_fail_holdout_surface(tmp_path):
    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=0):
        return {
            'top_candidates': [
                _candidate_summary(
                    candidate_id=search_space['candidate_id'],
                    blockers=['stress_non_positive'],
                    avg=0.004,
                    stress=-0.001,
                )
            ],
            'survivors': [],
        }

    result = validate_research_manifest_holdout(
        _discovery_evaluation(),
        config_path='fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert result['status'] == 'holdout_failed'
    assert result['shadow_admissible'] is False
    assert result['rejection_reasons'] == ['stress_non_positive']
    assert result['recommended_next_action'] == 'reject_or_revise_manifest_before_shadow'


def test_holdout_validation_does_not_run_when_discovery_did_not_pass(tmp_path):
    calls = []
    result = validate_research_manifest_holdout(
        _discovery_evaluation(status='blocked', requires_holdout=False),
        config_path='fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    assert calls == []
    assert result['status'] == 'not_eligible_for_holdout'
    assert result['shadow_admissible'] is False
    assert result['recommended_next_action'] == 'do_not_validate_blocked_discovery_candidate'


def test_holdout_ineligible_summary_strips_forged_discovery_shadow_admissible_flag(tmp_path):
    discovery = _discovery_evaluation(status='blocked', requires_holdout=False)
    discovery['shadow_admissible'] = True

    result = validate_research_manifest_holdout(
        discovery,
        config_path='fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=lambda *args, **kwargs: None,
    )

    assert result['shadow_admissible'] is False
    assert result['discovery_evaluation_summary']['shadow_admissible'] is False


def test_holdout_validation_rejects_unwindowed_discovery_without_running_autoresearch(tmp_path):
    calls = []
    result = validate_research_manifest_holdout(
        _discovery_evaluation(include_window=False),
        config_path='fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    assert calls == []
    assert result['status'] == 'not_eligible_for_holdout'
    assert result['shadow_admissible'] is False
    assert result['rejection_reasons'] == ['discovery_window_mismatch_or_missing']



def test_holdout_validation_rejects_mismatched_holdout_candidate_output(tmp_path):
    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=0):
        return {
            'top_candidates': [
                _candidate_summary(
                    candidate_id='wrong-candidate-id',
                    blockers=[],
                    avg=0.008,
                    stress=0.002,
                )
            ],
            'survivors': [],
        }

    result = validate_research_manifest_holdout(
        _discovery_evaluation(),
        config_path='fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert result['status'] == 'holdout_failed'
    assert result['shadow_admissible'] is False
    assert result['candidate_summary']['candidate_id'] == 'wrong-candidate-id'
    assert 'holdout_candidate_id_mismatch' in result['rejection_reasons']



def test_holdout_validation_rejects_multiple_holdout_candidate_outputs(tmp_path):
    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=0):
        return {
            'top_candidates': [_candidate_summary(), _candidate_summary(candidate_id='unexpected-second')],
            'survivors': [],
        }

    result = validate_research_manifest_holdout(
        _discovery_evaluation(),
        config_path='fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert result['status'] == 'holdout_failed'
    assert result['shadow_admissible'] is False
    assert result['rejection_reasons'] == ['holdout_candidate_count_not_one']



def test_manifest_slate_holdout_writes_counts_for_discovery_passes_only(tmp_path):
    pass_eval = _discovery_evaluation()
    blocked_eval = _discovery_evaluation(
        _breakout_manifest(candidate_id='asset-specific-eth-usd-breakout_activity', universe=['ETH-USD']),
        status='blocked',
        requires_holdout=False,
    )
    calls = []

    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=0):
        calls.append(search_space['candidate_id'])
        return {'top_candidates': [_candidate_summary(candidate_id=search_space['candidate_id'])], 'survivors': []}

    latest_path = tmp_path / 'fast-desk-holdout-latest.json'
    payload = validate_manifest_slate_holdout(
        {
            'packet_type': 'fast_desk_discovery_evaluation_slate',
            'status': 'ready',
            'evaluations': [pass_eval, blocked_eval],
        },
        config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml',
        artifact_root=tmp_path / 'runs',
        json_out=latest_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert calls == ['asset-specific-btc-usd-breakout_activity']
    assert latest_path.exists()
    assert payload['packet_type'] == 'fast_desk_holdout_validation_slate'
    assert payload['status'] == 'ready'
    assert payload['evaluation_count'] == 2
    assert payload['eligible_count'] == 1
    assert payload['passed_count'] == 1
    assert payload['failed_count'] == 0
    assert payload['ineligible_count'] == 1
    assert payload['holdout_admissible_count'] == 1
    assert payload['shadow_admissible_count'] == 0
    assert payload['recommended_next_action'] == 'run_plateau_selection_before_packet_builder'
