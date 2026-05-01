from pathlib import Path

from trading.research_family_library import build_manifest_from_family
from trading.research_manifest import PROMOTION_BOUNDARY
from trading.upstream_research_evaluator import (
    DISCOVERY_PROMOTION_BOUNDARY,
    evaluate_manifest_slate_discovery,
    evaluate_research_manifest_discovery,
    manifest_to_autoresearch_search_space,
)
from trading.upstream_research_scoring import extract_candidate_attribution, score_discovery_candidate


def _breakout_manifest(**overrides):
    manifest = build_manifest_from_family(
        'breakout_activity',
        candidate_id='asset-specific-btc-usd-breakout_activity',
        universe=['BTC-USD'],
        session_policy={'name': 'us_extended', 'start_hour_utc': 13, 'end_hour_utc': 22, 'timezone': 'UTC'},
        generation_source={
            'type': 'blocker_mining',
            'source_artifact': 'fast-desk-autoresearch-latest.json',
            'source_blockers': ['negative_asset_average'],
        },
        parent_candidate_ids=['blocked-parent-1'],
        entry_parameters={
            'compression_threshold_pct': 1.5,
            'breakout_buffer_pct': 0.0,
            'breakout_lookback_bars': 5,
            'compression_lookback_bars': 7,
            'trend_lookback_bars': 13,
            'activity_ratio_threshold': 1.15,
        },
        exit_parameters={
            'stop_loss_pct': 1.25,
            'take_profit_pct': 3.5,
            'max_holding_bars': 9,
            'exit_on_trend_break': False,
        },
        risk_envelope={
            'max_notional_usd': 75.0,
            'max_open_positions': 1,
            'execution_profile': 'research_only_no_execution',
        },
    )
    manifest.update(overrides)
    return manifest


def _candidate_summary(
    candidate_id='asset-specific-btc-usd-breakout_activity',
    blockers=None,
    *,
    family='breakout_activity',
    window_stage='discovery',
    window_start=0.0,
    window_end=0.67,
    total_trades=49,
    include_stress=True,
):
    blockers = blockers if blockers is not None else []
    summary = {
        'candidate_id': candidate_id,
        'family': family,
        'score': -0.125,
        'avg_net_return_pct': 0.008,
        'total_trades': total_trades,
        'bar_window_start_fraction': window_start,
        'bar_window_end_fraction': window_end,
        'research_window_stage': window_stage,
        'readiness_blockers': list(blockers),
        'baseline_summary': {
            'avg_net_return_pct': 0.008,
            'total_trades': total_trades,
            'per_asset_avg_return_pct': {'BTC-USD': 0.008},
            'per_asset_trade_count': {'BTC-USD': total_trades},
            'session_trade_counts': {'us': 42, 'asia': 7},
            'regime_counts': {'trend': 31, 'compressed': 18},
            'session_concentration': 0.857143,
            'dominant_regime_share': 0.632653,
        },
        'stress_summary': {
            'avg_net_return_pct': 0.001,
            'total_trades': total_trades,
            'per_asset_avg_return_pct': {'BTC-USD': 0.001},
            'per_asset_trade_count': {'BTC-USD': total_trades},
            'session_trade_counts': {'us': 42, 'asia': 7},
            'regime_counts': {'trend': 31, 'compressed': 18},
        },
    }
    if include_stress:
        summary['stress_avg_net_return_pct'] = 0.001
    return summary


def test_manifest_to_autoresearch_search_space_preserves_exact_discovery_contract():
    search_space = manifest_to_autoresearch_search_space(_breakout_manifest())

    assert search_space['candidate_id'] == 'asset-specific-btc-usd-breakout_activity'
    assert search_space['families'] == ['breakout_activity']
    assert search_space['session_windows'] == [('us_extended', 13, 22)]
    assert search_space['compression_values'] == [1.5]
    assert search_space['buffer_values'] == [0.0]
    assert search_space['stop_values'] == [1.25]
    assert search_space['take_values'] == [3.5]
    assert search_space['hold_values'] == [9]
    assert search_space['activity_values'] == [1.15]
    assert search_space['breakout_lookback_values'] == [5]
    assert search_space['compression_lookback_values'] == [7]
    assert search_space['trend_lookback_values'] == [13]
    assert search_space['position_size_values'] == [75.0]
    assert search_space['exit_on_trend_break_values'] == [False]
    assert 'entrypoint' not in str(search_space)
    assert 'runtime_config_path' not in str(search_space)


def test_scoring_preserves_rejection_reasons_and_attribution():
    blocked = _candidate_summary(blockers=['stress_non_positive', 'negative_asset_average'])

    score = score_discovery_candidate(blocked)
    attribution = extract_candidate_attribution(blocked)

    assert score['status'] == 'blocked'
    assert score['score'] == -0.125
    assert score['rejection_reasons'] == ['stress_non_positive', 'negative_asset_average']
    assert score['requires_holdout'] is False
    assert attribution['per_symbol']['BTC-USD']['avg_return_pct'] == 0.008
    assert attribution['per_symbol']['BTC-USD']['trade_count'] == 49
    assert attribution['per_session_trade_count'] == {'us': 42, 'asia': 7}
    assert attribution['per_regime_trade_count'] == {'trend': 31, 'compressed': 18}


def test_scoring_rejects_missing_stress_and_manifest_filter_failures():
    thin_candidate = _candidate_summary(total_trades=1, include_stress=False)

    score = score_discovery_candidate(
        thin_candidate,
        filters=[
            {'filter_id': 'min_trade_count', 'parameters': {'min_trades': 30}},
            {'filter_id': 'stress_positive_required', 'parameters': {'min_stress_avg_net_return_pct': 0.0}},
        ],
    )

    assert score['status'] == 'blocked'
    assert 'missing_stress_avg_net_return_pct' in score['rejection_reasons']
    assert 'min_trade_count_not_met' in score['rejection_reasons']
    assert score['requires_holdout'] is False


def test_evaluate_manifest_discovery_runs_exact_candidate_without_packets(tmp_path):
    calls = []

    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=10):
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
        return {
            'top_candidates': [_candidate_summary()],
            'survivors': [_candidate_summary()],
            'search_space': {'candidate_count': 1},
        }

    evaluation = evaluate_research_manifest_discovery(
        _breakout_manifest(),
        config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert len(calls) == 1
    assert calls[0]['symbols'] == ['BTC-USD']
    assert calls[0]['packet_root'] is None
    assert calls[0]['packet_limit'] == 0
    assert calls[0]['search_space']['candidate_id'] == 'asset-specific-btc-usd-breakout_activity'
    assert calls[0]['search_space']['bar_window_start_fraction'] == 0.0
    assert calls[0]['search_space']['bar_window_end_fraction'] == 0.67
    assert calls[0]['search_space']['research_window_stage'] == 'discovery'
    assert evaluation['packet_type'] == 'fast_desk_discovery_evaluation'
    assert evaluation['status'] == 'discovery_passed_requires_holdout'
    assert evaluation['promotion_boundary'] == DISCOVERY_PROMOTION_BOUNDARY
    assert evaluation['manifest']['promotion_boundary'] == PROMOTION_BOUNDARY
    assert evaluation['shadow_admissible'] is False
    assert evaluation['requires_holdout'] is True
    assert evaluation['candidate_summary']['candidate_id'] == 'asset-specific-btc-usd-breakout_activity'
    assert evaluation['window_plan']['packet_type'] == 'fast_desk_research_window_plan'
    assert evaluation['discovery_window']['stage'] == 'discovery'
    assert evaluation['discovery_window']['bar_fraction_start'] == 0.0
    assert evaluation['discovery_window']['bar_fraction_end'] == 0.67
    assert evaluation['attribution']['per_symbol']['BTC-USD']['trade_count'] == 49
    assert evaluation['stability_context']['status'] == 'pending_task_6_plateau_selector'


def test_evaluate_manifest_discovery_rejects_mismatched_candidate_output(tmp_path):
    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=10):
        return {
            'top_candidates': [_candidate_summary(candidate_id='wrong-candidate-id')],
            'survivors': [],
        }

    evaluation = evaluate_research_manifest_discovery(
        _breakout_manifest(),
        config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert evaluation['status'] == 'blocked'
    assert evaluation['requires_holdout'] is False
    assert evaluation['shadow_admissible'] is False
    assert 'discovery_candidate_id_mismatch' in evaluation['rejection_reasons']


def test_evaluate_manifest_discovery_rejects_multiple_or_unwindowed_outputs(tmp_path):
    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=10):
        return {
            'top_candidates': [
                _candidate_summary(window_stage='custom'),
                _candidate_summary(candidate_id='unexpected-second'),
            ],
            'survivors': [],
        }

    evaluation = evaluate_research_manifest_discovery(
        _breakout_manifest(),
        config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert evaluation['status'] == 'blocked'
    assert evaluation['requires_holdout'] is False
    assert evaluation['rejection_reasons'] == ['discovery_candidate_count_not_one']


def test_evaluate_manifest_slate_discovery_writes_latest_artifact(tmp_path):
    manifests = [_breakout_manifest(), _breakout_manifest(candidate_id='asset-specific-eth-usd-breakout_activity', universe=['ETH-USD'])]

    def fake_run_autoresearch(config_path, json_out, symbols, interval='1h', period='60d', search_space=None, packet_root=None, packet_limit=10):
        return {
            'top_candidates': [_candidate_summary(candidate_id=search_space['candidate_id'], blockers=['stress_non_positive'])],
            'survivors': [],
            'search_space': {'candidate_count': 1},
        }

    latest_path = tmp_path / 'fast-desk-discovery-latest.json'
    payload = evaluate_manifest_slate_discovery(
        manifests,
        config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml',
        artifact_root=tmp_path / 'runs',
        json_out=latest_path,
        run_autoresearch_func=fake_run_autoresearch,
    )

    assert latest_path.exists()
    assert payload['packet_type'] == 'fast_desk_discovery_evaluation_slate'
    assert payload['status'] == 'ready'
    assert payload['manifest_count'] == 2
    assert payload['evaluation_count'] == 2
    assert payload['passed_count'] == 0
    assert payload['blocked_count'] == 2
    assert all(item['shadow_admissible'] is False for item in payload['evaluations'])


def test_unsupported_manifest_family_is_rejected_without_running_autoresearch(tmp_path):
    calls = []
    manifest = build_manifest_from_family(
        'event_shock_fade',
        candidate_id='shock-fade-btc-001',
        universe=['BTC-USD'],
        generation_source={'type': 'template_expansion'},
    )

    evaluation = evaluate_research_manifest_discovery(
        manifest,
        config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml',
        artifact_root=tmp_path,
        run_autoresearch_func=lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    assert calls == []
    assert evaluation['status'] == 'unsupported_family_for_current_evaluator'
    assert evaluation['rejection_reasons'] == ['unsupported_family_for_current_evaluator']
    assert evaluation['shadow_admissible'] is False
