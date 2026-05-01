from pathlib import Path

from trading.intraday_autoresearch import build_candidate_id, build_candidate_packet, run_autoresearch
from trading.intraday_replay import HistoricalBar


def make_cfg(tmp_path):
    path = tmp_path / 'trading.yaml'
    path.write_text(
        """mode: paper
venue: coinbase
symbols: [BTC-USD]
intraday_engine:
  enabled: true
  strategy_name: intraday_breakout_v1
  event_symbols: [BTC-USD]
  poll_interval_seconds: 15
  max_events_per_run: 10
  bootstrap_source: polling
  bar_interval: 1h
  lookback_bars: 24
  breakout_lookback_bars: 6
  compression_lookback_bars: 6
  compression_threshold_pct: 2.5
  trend_lookback_bars: 12
  breakout_buffer_pct: 0.2
  session_start_hour_utc: 15
  session_end_hour_utc: 17
  position_size_notional_usd: 50.0
  activity_ratio_threshold: 1.0
  exit_stop_loss_pct: 1.5
  exit_take_profit_pct: 3.0
  max_holding_hours: 24
  exit_on_trend_break: true
risk:
  max_notional_per_position_usd: 100.0
  max_total_gross_exposure_usd: 500.0
  max_open_positions: 3
""",
        encoding='utf-8',
    )
    return path


def make_bars(count=300):
    bars = []
    base = 100.0
    for idx in range(count):
        close = base + (idx * 0.05)
        high = close + 0.1
        low = close - 0.1
        hour = idx % 24
        bars.append(
            HistoricalBar(
                timestamp=f"2026-04-{1 + idx // 24:02d}T{hour:02d}:00:00+00:00",
                open=close - 0.02,
                high=high,
                low=low,
                close=close,
                volume=1000.0 + idx,
            )
        )
    return bars


def test_build_candidate_id_respects_explicit_override():
    candidate = {
        'candidate_id': 'breakout-activity-challenger-a',
        'family': 'breakout_activity',
        'session_window_name': 'current',
        'session_start_hour_utc': 15,
        'session_end_hour_utc': 17,
        'compression_threshold_pct': 2.5,
        'breakout_buffer_pct': 0.2,
        'stop_loss_pct': 1.5,
        'take_profit_pct': 3.0,
        'max_holding_bars': 24,
        'position_size_notional_usd': 50.0,
        'breakout_lookback_bars': 6,
        'compression_lookback_bars': 6,
        'trend_lookback_bars': 12,
        'activity_ratio_threshold': 1.15,
    }
    assert build_candidate_id(candidate) == 'breakout-activity-challenger-a'


def _packet_candidate(readiness_blockers=None):
    summary = {
        'candidate_id': 'legacy-review-only-candidate',
        'family': 'breakout_basic',
        'readiness_blockers': list(readiness_blockers or []),
        'baseline_summary': {
            'total_trades': 50,
            'per_asset_trade_count': {'BTC-USD': 50},
            'session_trade_counts': {'test': 50},
            'max_drawdown_pct': -0.02,
            'worst_window_return_pct': -0.01,
            'longest_losing_streak': 2,
            'dispersion': 0.01,
            'dominant_regime_share': 0.5,
            'session_concentration': 0.5,
            'regime_counts': {'trend': 50},
        },
        'stress_summary': {
            'max_drawdown_pct': -0.03,
            'worst_window_return_pct': -0.02,
            'regime_counts': {'trend': 50},
        },
        'operator_safe_summary_line': 'review only candidate',
    }
    return summary


def test_legacy_autoresearch_packet_has_no_truthy_shadow_admissible_fields():
    packet = build_candidate_packet(_packet_candidate(readiness_blockers=[]))

    truthy_shadow_fields = [key for key, value in packet.items() if 'shadow_admissible' in key and bool(value)]
    assert truthy_shadow_fields == []
    assert packet['shadow_admissible'] is False
    assert packet['packet_role'] == 'review_only_requires_upstream_validation'


def test_run_autoresearch_rejects_explicit_candidate_id_for_multi_candidate_search_space(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    bars = make_bars()
    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', lambda symbol, interval='1h', period='60d': list(bars))
    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', lambda total, width, step: [(0, len(bars), 'full')])

    import pytest

    with pytest.raises(ValueError, match='single-candidate search space'):
        run_autoresearch(
            str(cfg_path),
            str(tmp_path / 'autoresearch.json'),
            symbols=['BTC-USD'],
            search_space={
                'candidate_id': 'should-fail',
                'families': ['breakout_basic'],
                'session_windows': [('test_window', 15, 17)],
                'compression_values': [2.0],
                'buffer_values': [0.0, 0.1],
                'stop_values': [1.0],
                'take_values': [2.0],
                'hold_values': [4],
                'activity_values': [1.0],
                'retest_values': [0.2],
                'peer_confirmation_counts': [1],
                'peer_breakout_tolerances': [0.25],
            },
            packet_root=tmp_path / 'packets',
        )


def test_run_autoresearch_marks_missing_symbol_history_as_blocker(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    bars = make_bars()

    def fake_loader(symbol, interval='1h', period='60d'):
        if symbol == 'BTC-USD':
            return list(bars)
        return list(bars[:20])

    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', fake_loader)
    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', lambda total, width, step: [(0, len(bars), 'full')] if total >= len(bars) else [])

    payload = run_autoresearch(
        str(cfg_path),
        str(tmp_path / 'autoresearch.json'),
        symbols=['BTC-USD', 'ETH-USD'],
        search_space={
            'candidate_id': 'partial-universe-test',
            'families': ['breakout_basic'],
            'session_windows': [('test_window', 15, 17)],
            'compression_values': [2.0],
            'buffer_values': [0.0],
            'stop_values': [1.0],
            'take_values': [2.0],
            'hold_values': [4],
            'activity_values': [1.0],
            'retest_values': [0.2],
            'peer_confirmation_counts': [1],
            'peer_breakout_tolerances': [0.25],
        },
        packet_root=tmp_path / 'packets',
        packet_limit=1,
    )

    top = payload['top_candidates'][0]
    assert top['per_asset_trade_count']['ETH-USD'] == 0
    assert 'insufficient_asset_trade_count' in top['readiness_blockers']


def test_run_autoresearch_writes_candidate_packets(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    json_out = tmp_path / 'autoresearch.json'
    packet_root = tmp_path / 'packets'
    bars = make_bars()

    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', lambda symbol, interval='1h', period='60d': list(bars))
    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', lambda total, width, step: [(0, len(bars), 'full')])

    payload = run_autoresearch(
        str(cfg_path),
        str(json_out),
        symbols=['BTC-USD'],
        search_space={
            'candidate_id': 'shadow-basic-test-candidate',
            'families': ['breakout_basic'],
            'session_windows': [('test_window', 15, 17)],
            'compression_values': [2.0],
            'buffer_values': [0.0],
            'stop_values': [1.0],
            'take_values': [2.0],
            'hold_values': [4],
            'activity_values': [1.0],
            'retest_values': [0.2],
            'peer_confirmation_counts': [1],
            'peer_breakout_tolerances': [0.25],
        },
        packet_root=packet_root,
        packet_limit=1,
    )

    assert json_out.exists()
    assert payload['top_candidates']
    top = payload['top_candidates'][0]
    assert top['candidate_id'] == 'shadow-basic-test-candidate'
    assert top['baseline_summary']['total_trades'] >= 0
    assert top['stress_summary']['total_trades'] >= 0
    assert payload['packet_paths']

    packet_path = Path(payload['packet_paths'][0])
    assert packet_path.exists()
    packet = __import__('json').loads(packet_path.read_text(encoding='utf-8'))
    assert packet['candidate_id'] == top['candidate_id']
    assert packet['family'] == 'breakout_basic'
    assert packet['shadow_admissible'] is False
    assert packet['packet_role'] == (
        'review_only_blocked_candidate' if top['readiness_blockers'] else 'review_only_requires_upstream_validation'
    )
    assert packet['promotion_boundary'] == 'legacy_autoresearch_packet_requires_discovery_holdout_plateau'
    assert 'frozen_parameters' in packet
    assert 'baseline_summary' in packet
    assert 'stress_summary' in packet
    assert 'readiness_blockers' in packet
    assert 'operator_safe_summary_line' in packet


def test_run_autoresearch_attaches_theory_slate(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    json_out = tmp_path / 'autoresearch.json'
    bars = make_bars()

    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', lambda symbol, interval='1h', period='60d': list(bars))
    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', lambda total, width, step: [(0, len(bars), 'full')])

    payload = run_autoresearch(
        str(cfg_path),
        str(json_out),
        symbols=['BTC-USD'],
        search_space={
            'families': ['breakout_basic'],
            'session_windows': [('test_window', 15, 17)],
            'compression_values': [2.0],
            'buffer_values': [0.0],
            'stop_values': [1.0],
            'take_values': [2.0],
            'hold_values': [4],
            'activity_values': [1.0],
            'retest_values': [0.2],
            'peer_confirmation_counts': [1],
            'peer_breakout_tolerances': [0.25],
        },
        packet_root=tmp_path / 'packets',
        packet_limit=1,
    )

    assert payload['theory_slate']['packet_type'] == 'fast_desk_theory_slate'
    assert payload['theory_slate']['source_summary']['top_candidate_count'] == len(payload['top_candidates'])
    persisted = __import__('json').loads(json_out.read_text(encoding='utf-8'))
    assert persisted['theory_slate'] == payload['theory_slate']


def test_run_autoresearch_embeds_sanitized_theory_summary_without_entrypoints(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    json_out = tmp_path / 'autoresearch.json'
    bars = make_bars()

    def fake_theory_slate(autoresearch_payload, *, symbols=None):
        return {
            'packet_type': 'entrypoint_shadow_packet',
            'status': 'runtime_config_path_ready',
            'source_summary': {
                'top_candidate_count': len(autoresearch_payload['top_candidates']),
                'entrypoint': 'trading.intraday_autoresearch.run_autoresearch',
                'operator_note': 'shadow gate must not leak from raw theory slate',
            },
            'blocker_counts': {'negative_asset_average': 1, 'shadow_gate_reference': 1, 'call-able': 1},
            'hypotheses': [
                {
                    'hypothesis_id': 'entry-point-shadow-hypothesis',
                    'execution_boundary': 'research_only_no_runtime_mutation',
                    'proposed_searches': [
                        {
                            'search_id': 'asset-specific-btc-breakout-basic',
                            'entrypoint': 'trading.intraday_autoresearch.run_autoresearch',
                            'promotion_boundary': 'normal_autoresearch_packet_shadow_gates',
                        }
                    ],
                },
                {
                    'hypothesis_id': 'asset_specific_cohorts',
                    'execution_boundary': 'research_only_no_runtime_mutation',
                    'proposed_searches': [],
                },
            ],
            'recommended_next_action': 'run_theory_searches_then_reenter_autoresearch_packet_shadow_gates',
        }

    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', lambda symbol, interval='1h', period='60d': list(bars))
    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', lambda total, width, step: [(0, len(bars), 'full')])
    monkeypatch.setattr('trading.fast_desk_theory_engine.generate_theory_slate', fake_theory_slate)

    payload = run_autoresearch(
        str(cfg_path),
        str(json_out),
        symbols=['BTC-USD'],
        search_space={
            'families': ['breakout_basic'],
            'session_windows': [('test_window', 15, 17)],
            'compression_values': [2.0],
            'buffer_values': [0.0],
            'stop_values': [1.0],
            'take_values': [2.0],
            'hold_values': [4],
            'activity_values': [1.0],
            'retest_values': [0.2],
            'peer_confirmation_counts': [1],
            'peer_breakout_tolerances': [0.25],
        },
        packet_root=tmp_path / 'packets',
        packet_limit=1,
    )

    theory_text = __import__('json').dumps(payload['theory_slate']).lower()
    assert 'entrypoint' not in theory_text
    assert 'callable' not in theory_text
    assert 'config' not in theory_text
    assert 'proposed_searches' not in theory_text
    assert 'shadow' not in theory_text
    assert payload['theory_slate']['packet_type'] == 'fast_desk_theory_slate'
    assert payload['theory_slate']['status'] == 'unknown'
    assert payload['theory_slate']['blocker_counts'] == {'negative_asset_average': 1}
    assert payload['theory_slate']['hypothesis_ids'] == ['asset_specific_cohorts']
    assert payload['theory_slate']['execution_boundary'] == 'embedded_theory_summary_research_only_no_runtime_calls'



def test_run_autoresearch_honors_exact_candidate_search_space_overrides(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    json_out = tmp_path / 'autoresearch.json'
    bars = make_bars()

    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', lambda symbol, interval='1h', period='60d': list(bars))
    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', lambda total, width, step: [(0, len(bars), 'full')])

    payload = run_autoresearch(
        str(cfg_path),
        str(json_out),
        symbols=['BTC-USD'],
        search_space={
            'candidate_id': 'exact-manifest-override-test',
            'families': ['breakout_activity'],
            'session_windows': [('manifest_window', 13, 22)],
            'compression_values': [1.5],
            'buffer_values': [0.0],
            'stop_values': [1.25],
            'take_values': [3.5],
            'hold_values': [9],
            'activity_values': [1.15],
            'retest_values': [0.2],
            'peer_confirmation_counts': [1],
            'peer_breakout_tolerances': [0.25],
            'breakout_lookback_values': [5],
            'compression_lookback_values': [7],
            'trend_lookback_values': [13],
            'position_size_values': [75.0],
            'exit_on_trend_break_values': [False],
        },
        packet_root=tmp_path / 'packets',
        packet_limit=1,
    )

    top = payload['top_candidates'][0]
    assert top['candidate_id'] == 'exact-manifest-override-test'
    assert top['session_window_name'] == 'manifest_window'
    assert top['breakout_lookback_bars'] == 5
    assert top['compression_lookback_bars'] == 7
    assert top['trend_lookback_bars'] == 13
    assert top['position_size_notional_usd'] == 75.0
    assert top['exit_on_trend_break'] is False



def test_run_autoresearch_applies_bar_fraction_window_before_simulation(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    json_out = tmp_path / 'autoresearch.json'
    bars = make_bars(count=100)
    observed_totals = []

    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', lambda symbol, interval='1h', period='60d': list(bars))

    def fake_window_slices(total, width, step):
        observed_totals.append(total)
        return [(0, total, 'fraction-window')]

    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', fake_window_slices)

    payload = run_autoresearch(
        str(cfg_path),
        str(json_out),
        symbols=['BTC-USD'],
        search_space={
            'candidate_id': 'holdout-window-test',
            'families': ['breakout_basic'],
            'session_windows': [('test_window', 15, 17)],
            'compression_values': [2.0],
            'buffer_values': [0.0],
            'stop_values': [1.0],
            'take_values': [2.0],
            'hold_values': [4],
            'activity_values': [1.0],
            'retest_values': [0.2],
            'peer_confirmation_counts': [1],
            'peer_breakout_tolerances': [0.25],
            'bar_window_start_fraction': 0.25,
            'bar_window_end_fraction': 0.75,
            'research_window_stage': 'holdout',
        },
        packet_root=None,
    )

    assert observed_totals == [50]
    assert payload['search_space']['bar_window'] == {
        'start_fraction': 0.25,
        'end_fraction': 0.75,
        'stage': 'holdout',
        'per_symbol': {
            'BTC-USD': {
                'bar_count': 50,
                'first_timestamp': make_bars(count=100)[25].timestamp,
                'last_timestamp': make_bars(count=100)[74].timestamp,
            }
        },
    }
    assert payload['top_candidates'][0]['bar_window_start_fraction'] == 0.25
    assert payload['top_candidates'][0]['bar_window_end_fraction'] == 0.75
    assert payload['top_candidates'][0]['research_window_stage'] == 'holdout'



def test_run_autoresearch_writes_review_only_packets_when_no_survivors(monkeypatch, tmp_path):
    cfg_path = make_cfg(tmp_path)
    json_out = tmp_path / 'autoresearch.json'
    packet_root = tmp_path / 'packets'
    bars = make_bars()

    def fake_loader(symbol, interval='1h', period='60d'):
        if symbol == 'BTC-USD':
            return list(bars)
        return list(bars[:20])

    monkeypatch.setattr('trading.intraday_replay.load_intraday_bars', fake_loader)
    monkeypatch.setattr('trading.intraday_autoresearch._window_slices', lambda total, width, step: [(0, len(bars), 'full')] if total >= len(bars) else [])

    payload = run_autoresearch(
        str(cfg_path),
        str(json_out),
        symbols=['BTC-USD', 'ETH-USD'],
        search_space={
            'families': ['breakout_basic'],
            'session_windows': [('test_window', 15, 17)],
            'compression_values': [2.0],
            'buffer_values': [0.0],
            'stop_values': [1.0],
            'take_values': [2.0],
            'hold_values': [4],
            'activity_values': [1.0],
            'retest_values': [0.2],
            'peer_confirmation_counts': [1],
            'peer_breakout_tolerances': [0.25],
        },
        packet_root=packet_root,
        packet_limit=1,
    )

    assert payload['survivors'] == []
    assert payload['packet_paths']
    packet = __import__('json').loads(Path(payload['packet_paths'][0]).read_text(encoding='utf-8'))
    assert packet['packet_role'] == 'review_only_blocked_candidate'
    assert packet['shadow_admissible'] is False
    assert 'insufficient_asset_trade_count' in packet['readiness_blockers']
