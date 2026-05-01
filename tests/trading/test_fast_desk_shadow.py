import json

from trading.fast_desk_shadow import load_shadow_registry, run_fast_desk_shadow_cycle


class FakeMarket:
    def __init__(self, closes, volumes):
        self.closes = closes
        self.volumes = volumes

    def get_recent_closes(self, symbol, interval, lookback_bars):
        return list(self.closes[symbol])

    def get_recent_volumes(self, symbol, interval, lookback_bars):
        return list(self.volumes[symbol])

    def get_latest_price(self, symbol):
        return float(self.closes[symbol][-1])


def write_cfg(path, strategy_name='intraday_breakout_v1', activity_ratio_threshold=None):
    activity_line = f"  activity_ratio_threshold: {activity_ratio_threshold}\n" if activity_ratio_threshold is not None else ''
    path.write_text(
        f"""mode: paper
venue: coinbase
symbols: [BTC-USD, ETH-USD]
intraday_engine:
  enabled: true
  strategy_name: {strategy_name}
  event_symbols: [BTC-USD, ETH-USD]
  poll_interval_seconds: 15
  max_events_per_run: 10
  bootstrap_source: polling
  bar_interval: 1h
  lookback_bars: 24
  breakout_lookback_bars: 6
  compression_lookback_bars: 6
  compression_threshold_pct: 2.5
  trend_lookback_bars: 12
  breakout_buffer_pct: 0.0
  session_start_hour_utc: 13
  session_end_hour_utc: 22
  position_size_notional_usd: 50.0
{activity_line}  exit_stop_loss_pct: 1.5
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


def test_load_shadow_registry_reads_candidate_entries(tmp_path):
    registry_path = tmp_path / 'fast-desk-shadow-candidates.yaml'
    registry_path.write_text(
        """candidates:
  - candidate_id: baseline-fast-desk
    enabled: true
    family: breakout_basic
    config_path: /tmp/fast-desk.yaml
  - candidate_id: breakout-activity-challenger-a
    enabled: false
    family: breakout_activity
    config_path: /tmp/fast-desk-paper-challenger-a.yaml
""",
        encoding='utf-8',
    )
    candidates = load_shadow_registry(registry_path)
    assert len(candidates) == 2
    assert candidates[0]['candidate_id'] == 'baseline-fast-desk'
    assert candidates[1]['family'] == 'breakout_activity'


def test_run_fast_desk_shadow_cycle_rejects_incomplete_packet(tmp_path):
    baseline_cfg = tmp_path / 'fast-desk.yaml'
    write_cfg(baseline_cfg, strategy_name='intraday_breakout_v1')
    packet_path = tmp_path / 'incomplete.json'
    packet_path.write_text(
        json.dumps(
            {
                'candidate_id': 'incomplete-packet',
                'family': 'breakout_activity',
                'frozen_parameters': {
                    'candidate_id': 'incomplete-packet',
                    'family': 'breakout_activity',
                },
            },
            indent=2,
        ),
        encoding='utf-8',
    )
    registry_path = tmp_path / 'fast-desk-shadow-candidates.yaml'
    registry_path.write_text(
        f"""candidates:
  - candidate_id: incomplete-packet
    enabled: true
    family: breakout_activity
    config_path: {baseline_cfg}
    packet_path: {packet_path}
""",
        encoding='utf-8',
    )
    market = FakeMarket(
        {'BTC-USD': [100.0] * 24, 'ETH-USD': [200.0] * 24},
        {'BTC-USD': [100.0] * 24, 'ETH-USD': [200.0] * 24},
    )
    payload = run_fast_desk_shadow_cycle(registry_path=registry_path, json_out=tmp_path / 'shadow.json', provider=market, event_time='2026-04-18T16:00:00+00:00')
    assert payload['candidate_count'] == 1
    assert payload['active_count'] == 0
    assert payload['candidates'][0]['status'] == 'incomplete_packet'


def test_run_fast_desk_shadow_cycle_rejects_unsupported_packet_family(tmp_path):
    baseline_cfg = tmp_path / 'fast-desk.yaml'
    write_cfg(baseline_cfg, strategy_name='intraday_breakout_v1')
    packet_path = tmp_path / 'unsupported.json'
    packet_path.write_text(
        json.dumps(
            {
                'candidate_id': 'unsupported-peer-confirmation',
                'family': 'breakout_peer_confirmation',
                'frozen_parameters': {
                    'candidate_id': 'unsupported-peer-confirmation',
                    'family': 'breakout_peer_confirmation',
                    'session_window_name': 'current',
                    'session_start_hour_utc': 13,
                    'session_end_hour_utc': 22,
                    'compression_threshold_pct': 2.5,
                    'breakout_buffer_pct': 0.0,
                    'stop_loss_pct': 1.5,
                    'take_profit_pct': 3.0,
                    'max_holding_bars': 24,
                    'position_size_notional_usd': 50.0,
                    'bar_interval': '1h',
                    'lookback_bars': 24,
                    'breakout_lookback_bars': 6,
                    'compression_lookback_bars': 6,
                    'trend_lookback_bars': 12,
                    'exit_on_trend_break': True,
                },
            },
            indent=2,
        ),
        encoding='utf-8',
    )
    registry_path = tmp_path / 'fast-desk-shadow-candidates.yaml'
    registry_path.write_text(
        f"""candidates:
  - candidate_id: unsupported-peer-confirmation
    enabled: true
    family: breakout_peer_confirmation
    config_path: {baseline_cfg}
    packet_path: {packet_path}
""",
        encoding='utf-8',
    )
    market = FakeMarket(
        {'BTC-USD': [100.0] * 24, 'ETH-USD': [200.0] * 24},
        {'BTC-USD': [100.0] * 24, 'ETH-USD': [200.0] * 24},
    )
    payload = run_fast_desk_shadow_cycle(registry_path=registry_path, json_out=tmp_path / 'shadow.json', provider=market, event_time='2026-04-18T16:00:00+00:00')
    assert payload['candidate_count'] == 1
    assert payload['active_count'] == 0
    assert payload['candidates'][0]['status'] == 'runtime_unavailable'


def test_run_fast_desk_shadow_cycle_rejects_complete_research_only_packet(tmp_path):
    baseline_cfg = tmp_path / 'fast-desk.yaml'
    write_cfg(baseline_cfg, strategy_name='intraday_breakout_v1')
    packet_path = tmp_path / 'research-only.json'
    packet_path.write_text(
        json.dumps(
            {
                'packet_type': 'fast_desk_upstream_research_packet',
                'promotion_boundary': 'upstream_research_packet_requires_controller_shadow_admission',
                'shadow_admissible': False,
                'candidate_id': 'research-only-breakout-activity',
                'family': 'breakout_activity',
                'frozen_parameters': {
                    'candidate_id': 'research-only-breakout-activity',
                    'family': 'breakout_activity',
                    'session_window_name': 'current',
                    'session_start_hour_utc': 13,
                    'session_end_hour_utc': 22,
                    'compression_threshold_pct': 2.5,
                    'breakout_buffer_pct': 0.0,
                    'stop_loss_pct': 1.5,
                    'take_profit_pct': 3.0,
                    'max_holding_bars': 24,
                    'position_size_notional_usd': 50.0,
                    'bar_interval': '1h',
                    'lookback_bars': 24,
                    'breakout_lookback_bars': 6,
                    'compression_lookback_bars': 6,
                    'trend_lookback_bars': 12,
                    'exit_on_trend_break': True,
                    'activity_ratio_threshold': 1.15,
                },
            },
            indent=2,
        ),
        encoding='utf-8',
    )
    registry_path = tmp_path / 'fast-desk-shadow-candidates.yaml'
    registry_path.write_text(
        f"""candidates:
  - candidate_id: research-only-breakout-activity
    enabled: true
    family: breakout_activity
    config_path: {baseline_cfg}
    packet_path: {packet_path}
""",
        encoding='utf-8',
    )
    market = FakeMarket(
        {'BTC-USD': [100.0] * 24, 'ETH-USD': [200.0] * 24},
        {'BTC-USD': [100.0] * 24, 'ETH-USD': [200.0] * 24},
    )

    payload = run_fast_desk_shadow_cycle(registry_path=registry_path, json_out=tmp_path / 'shadow.json', provider=market, event_time='2026-04-18T16:00:00+00:00')

    assert payload['candidate_count'] == 1
    assert payload['active_count'] == 0
    result = payload['candidates'][0]
    assert result['status'] == 'packet_not_shadow_admitted'
    assert result['packet_shadow_admissible'] is False
    assert result['packet_promotion_boundary'] == 'upstream_research_packet_requires_controller_shadow_admission'


def test_run_fast_desk_shadow_cycle_evaluates_baseline_and_packet_wired_challenger(tmp_path):
    baseline_cfg = tmp_path / 'fast-desk.yaml'
    write_cfg(baseline_cfg, strategy_name='intraday_breakout_v1')

    packet_path = tmp_path / 'breakout-activity-challenger-a.json'
    packet_path.write_text(
        json.dumps(
            {
                'promotion_boundary': 'operator_shadow_admitted_exact_candidate_v1',
                'shadow_admissible': True,
                'candidate_id': 'breakout-activity-challenger-a',
                'family': 'breakout_activity',
                'frozen_parameters': {
                    'candidate_id': 'breakout-activity-challenger-a',
                    'family': 'breakout_activity',
                    'session_window_name': 'current',
                    'session_start_hour_utc': 13,
                    'session_end_hour_utc': 22,
                    'compression_threshold_pct': 2.5,
                    'breakout_buffer_pct': 0.0,
                    'stop_loss_pct': 1.5,
                    'take_profit_pct': 3.0,
                    'max_holding_bars': 24,
                    'position_size_notional_usd': 50.0,
                    'bar_interval': '1h',
                    'lookback_bars': 24,
                    'breakout_lookback_bars': 6,
                    'compression_lookback_bars': 6,
                    'trend_lookback_bars': 12,
                    'exit_on_trend_break': True,
                    'activity_ratio_threshold': 1.15,
                },
            },
            indent=2,
        ),
        encoding='utf-8',
    )

    registry_path = tmp_path / 'fast-desk-shadow-candidates.yaml'
    registry_path.write_text(
        f"""candidates:
  - candidate_id: baseline-fast-desk
    enabled: true
    family: breakout_basic
    config_path: {baseline_cfg}
  - candidate_id: breakout-activity-challenger-a
    enabled: true
    family: breakout_activity
    config_path: {baseline_cfg}
    packet_path: {packet_path}
""",
        encoding='utf-8',
    )
    json_out = tmp_path / 'fast-desk-shadow-parent-latest.json'
    market = FakeMarket(
        {
            'BTC-USD': [100.0, 100.1, 99.9, 100.0, 100.2, 100.1, 100.0, 100.3, 100.2, 100.1, 100.4, 100.5, 100.6, 100.7, 100.8, 100.9, 101.0, 101.1, 101.0, 101.1, 101.2, 101.3, 101.5, 103.0],
            'ETH-USD': [200.0, 200.1, 199.9, 200.0, 200.2, 200.1, 200.0, 200.3, 200.2, 200.1, 200.4, 200.5, 200.6, 200.7, 200.8, 200.9, 201.0, 201.1, 201.0, 201.1, 201.2, 201.3, 201.5, 203.0],
        },
        {
            'BTC-USD': [100, 102, 98, 101, 103, 99, 100, 101, 100, 99, 104, 105, 103, 106, 107, 105, 108, 107, 106, 108, 109, 110, 112, 170],
            'ETH-USD': [200, 202, 198, 201, 203, 199, 200, 201, 200, 199, 204, 205, 203, 206, 207, 205, 208, 207, 206, 208, 209, 210, 212, 280],
        },
    )

    payload = run_fast_desk_shadow_cycle(registry_path=registry_path, json_out=json_out, provider=market, event_time='2026-04-18T16:00:00+00:00')
    assert json_out.exists()
    assert payload['candidate_count'] == 2
    assert payload['active_count'] == 2
    assert {item['candidate_id'] for item in payload['candidates']} == {'baseline-fast-desk', 'breakout-activity-challenger-a'}
    for item in payload['candidates']:
        assert item['status'] == 'evaluated'
        assert item['signal_counts']
        assert item['latest_signal_by_symbol']
    challenger = next(item for item in payload['candidates'] if item['candidate_id'] == 'breakout-activity-challenger-a')
    assert challenger['strategy_name'] == 'breakout_activity'
    assert challenger['packet_path'] == str(packet_path)

    saved = json.loads(json_out.read_text(encoding='utf-8'))
    assert saved['candidate_count'] == 2
    assert saved['active_count'] == 2
