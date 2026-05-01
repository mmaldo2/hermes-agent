import json
from pathlib import Path

from trading.fast_desk_shadow import run_fast_desk_shadow_cycle
from trading.upstream_research_controller import (
    CONTROLLER_SHADOW_ADMITTED_BOUNDARY,
    UPSTREAM_RESEARCH_CONTROLLER_SCHEMA_VERSION,
    admit_upstream_research_packets_to_shadow,
)
from trading.upstream_research_packets import (
    UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY,
    UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION,
    UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY,
)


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


def _write_cfg(path: Path, strategy_name='intraday_breakout_v1'):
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


def _research_packet(candidate_id='selected-stable'):
    return {
        'packet_type': 'fast_desk_upstream_research_packet',
        'packet_schema_version': UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION,
        'status': 'research_packet_built_requires_controller',
        'candidate_id': candidate_id,
        'family': 'breakout_activity',
        'packet_role': 'research_only_exact_candidate_packet',
        'promotion_boundary': UPSTREAM_RESEARCH_PACKET_PROMOTION_BOUNDARY,
        'shadow_admissible': False,
        'manifest': {
            'candidate_id': candidate_id,
            'family': 'breakout_activity',
            'universe': ['BTC-USD', 'ETH-USD'],
            'expected_edge_statement': 'Activity-confirmed breakout should improve follow-through.',
            'invalidation_rule': 'Invalidate if holdout or shadow fails activity-confirmed follow-through.',
        },
        'theory_statement': 'Activity-confirmed breakout should improve follow-through.',
        'invalidation_rule': 'Invalidate if holdout or shadow fails activity-confirmed follow-through.',
        'frozen_parameters': {
            'candidate_id': candidate_id,
            'family': 'breakout_activity',
            'session_window_name': 'current',
            'session_start_hour_utc': 13,
            'session_end_hour_utc': 22,
            'compression_threshold_pct': 2.5,
            'breakout_buffer_pct': 0.0,
            'stop_loss_pct': 1.5,
            'take_profit_pct': 3.0,
            'max_holding_bars': 24,
            'bar_interval': '1h',
            'lookback_bars': 24,
            'breakout_lookback_bars': 6,
            'compression_lookback_bars': 6,
            'trend_lookback_bars': 12,
            'exit_on_trend_break': True,
            'activity_ratio_threshold': 1.0,
        },
        'discovery_window_summary': {'status': 'discovery_passed_requires_holdout', 'score': 0.62},
        'holdout_window_summary': {'status': 'holdout_passed_requires_plateau', 'score': 0.56},
        'stability_summary': {'plateau_status': 'stable_plateau', 'plateau_score': 0.80},
        'neighbor_candidate_ids': ['selected-neighbor'],
        'expected_shadow_behavior': {
            'expected_trade_frequency': {'holdout_total_trades': 42},
            'expected_symbol_contribution': {'per_asset_trade_count': {'BTC-USD': 22, 'ETH-USD': 20}},
            'expected_session_distribution': {'session_trade_counts': {'us_extended': 34}},
            'expected_regime_exposure': {'regime_counts': {'trend': 25}},
        },
        'candidate_summary': {
            'candidate_id': candidate_id,
            'family': 'breakout_activity',
            'score': 0.56,
            'total_trades': 42,
            'readiness_blockers': [],
        },
        'readiness_blockers': [],
        'rejection_reasons': [],
        'operator_safe_summary_line': f'{candidate_id} requires controller review before shadow.',
        'recommended_next_action': 'review_research_packet_then_controller_decides_shadow_admission',
    }


def _write_research_packet(packet_root, candidate_id='selected-stable'):
    packet_root.mkdir(parents=True, exist_ok=True)
    packet_path = packet_root / f'{candidate_id}.json'
    packet_path.write_text(json.dumps(_research_packet(candidate_id), indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return packet_path


def _packet_slate(packet_paths, *, status='ready'):
    candidate_ids = [Path(path).stem for path in packet_paths]
    return {
        'packet_type': 'fast_desk_upstream_research_packet_slate',
        'packet_schema_version': UPSTREAM_RESEARCH_PACKET_SCHEMA_VERSION,
        'status': status,
        'promotion_boundary': UPSTREAM_RESEARCH_PACKET_SLATE_PROMOTION_BOUNDARY,
        'selected_candidate_ids': candidate_ids,
        'built_candidate_ids': candidate_ids,
        'rejected_candidate_ids': [],
        'packet_count': len(packet_paths),
        'packet_paths': [str(path) for path in packet_paths],
        'shadow_admissible_count': 0,
        'candidate_results': [
            {
                'candidate_id': Path(path).stem,
                'status': 'packet_built',
                'rejection_reasons': [],
                'packet_path': str(path),
            }
            for path in packet_paths
        ],
        'rejection_reasons': [],
        'recommended_next_action': 'review_research_packets_then_controller_decides_shadow_admission',
    }


def _approval(candidate_id='selected-stable', *, notional=25.0, decision='approve_shadow'):
    return {
        'approval_type': 'fast_desk_shadow_admission_approval_v1',
        'candidate_id': candidate_id,
        'decision': decision,
        'operator_id': 'trading-hermes-test-operator',
        'reviewed_at': '2026-04-30T22:30:00+00:00',
        'review_reason': 'Stable plateau selected for bounded shadow observation.',
        'shadow_position_size_notional_usd': notional,
    }


def test_controller_requires_explicit_approval_and_emits_shadow_admitted_packet_without_registry_mutation(tmp_path):
    source_root = tmp_path / 'research-packets'
    research_packet_path = _write_research_packet(source_root, 'selected-stable')
    admitted_root = tmp_path / 'admitted-packets'
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    registry_path = tmp_path / 'fast-desk-shadow-candidates.yaml'

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([research_packet_path]),
        approvals=[_approval('selected-stable', notional=25.0)],
        admitted_packet_root=admitted_root,
        shadow_config_path=config_path,
        json_out=tmp_path / 'fast-desk-research-controller-latest.json',
    )

    assert payload['packet_type'] == 'fast_desk_upstream_research_controller_slate'
    assert payload['packet_schema_version'] == UPSTREAM_RESEARCH_CONTROLLER_SCHEMA_VERSION
    assert payload['status'] == 'ready'
    assert payload['admitted_candidate_ids'] == ['selected-stable']
    assert payload['shadow_admissible_count'] == 1
    assert payload['rejected_candidate_ids'] == []
    assert payload['shadow_registry_entries'] == [
        {
            'candidate_id': 'selected-stable',
            'enabled': True,
            'family': 'breakout_activity',
            'config_path': str(config_path),
            'packet_path': str(admitted_root / 'selected-stable.json'),
            'notes': 'controller shadow-admitted exact candidate; register at review boundary only',
        }
    ]
    assert not registry_path.exists()

    admitted_packet = json.loads((admitted_root / 'selected-stable.json').read_text(encoding='utf-8'))
    assert admitted_packet['packet_type'] == 'fast_desk_shadow_admitted_packet'
    assert admitted_packet['source_packet_type'] == 'fast_desk_upstream_research_packet'
    assert admitted_packet['source_research_packet_path'] == str(research_packet_path)
    assert admitted_packet['status'] == 'shadow_admitted_requires_registry_registration'
    assert admitted_packet['promotion_boundary'] == CONTROLLER_SHADOW_ADMITTED_BOUNDARY
    assert admitted_packet['shadow_admissible'] is True
    assert admitted_packet['frozen_parameters']['position_size_notional_usd'] == 25.0
    assert admitted_packet['admission_controller']['operator_id'] == 'trading-hermes-test-operator'
    assert admitted_packet['admission_controller']['decision'] == 'approve_shadow'
    source_packet = json.loads(research_packet_path.read_text(encoding='utf-8'))
    assert source_packet['shadow_admissible'] is False


def test_controller_does_not_admit_built_but_unapproved_packets(tmp_path):
    first = _write_research_packet(tmp_path / 'research-packets', 'approved-stable')
    second = _write_research_packet(tmp_path / 'research-packets', 'unapproved-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([first, second]),
        approvals=[_approval('approved-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
    )

    assert payload['status'] == 'ready'
    assert payload['admitted_candidate_ids'] == ['approved-stable']
    assert payload['skipped_candidate_ids'] == ['unapproved-stable']
    assert not (tmp_path / 'admitted-packets' / 'unapproved-stable.json').exists()


def test_controller_rejects_forged_or_already_shadow_admitted_source_packet(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'forged-stable')
    forged_packet = json.loads(packet_path.read_text(encoding='utf-8'))
    forged_packet['shadow_admissible'] = True
    forged_packet['promotion_boundary'] = CONTROLLER_SHADOW_ADMITTED_BOUNDARY
    packet_path.write_text(json.dumps(forged_packet, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[_approval('forged-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
    )

    assert payload['status'] == 'blocked'
    assert payload['admitted_candidate_ids'] == []
    assert payload['candidate_results'][0]['status'] == 'rejected'
    assert 'source_packet_not_research_only' in payload['candidate_results'][0]['rejection_reasons']
    assert not (tmp_path / 'admitted-packets' / 'forged-stable.json').exists()


def test_controller_rejects_missing_review_controls_and_notional_over_cap(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    bad_approval = _approval('selected-stable', notional=75.0)
    bad_approval['review_reason'] = ''

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[bad_approval],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        max_shadow_notional_usd=50.0,
    )

    assert payload['status'] == 'blocked'
    reasons = payload['candidate_results'][0]['rejection_reasons']
    assert 'approval_review_reason_required' in reasons
    assert 'shadow_notional_exceeds_controller_cap' in reasons
    assert not (tmp_path / 'admitted-packets' / 'selected-stable.json').exists()


def test_controller_refuses_to_overwrite_source_research_packet_when_roots_collide(tmp_path):
    source_root = tmp_path / 'research-packets'
    packet_path = _write_research_packet(source_root, 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[_approval('selected-stable')],
        admitted_packet_root=source_root,
        shadow_config_path=config_path,
    )

    assert payload['status'] == 'blocked'
    assert payload['admitted_candidate_ids'] == []
    assert payload['candidate_results'][0]['status'] == 'rejected'
    assert 'admitted_packet_path_matches_source_packet_path' in payload['candidate_results'][0]['rejection_reasons']
    source_after = json.loads(packet_path.read_text(encoding='utf-8'))
    assert source_after['packet_type'] == 'fast_desk_upstream_research_packet'
    assert source_after['shadow_admissible'] is False


def test_controller_refuses_json_out_that_would_overwrite_shadow_config(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    original_config = config_path.read_text(encoding='utf-8')

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=config_path,
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_shadow_config_path']
    assert config_path.read_text(encoding='utf-8') == original_config
    assert not (tmp_path / 'admitted-packets' / 'selected-stable.json').exists()


def test_controller_refuses_json_out_that_would_overwrite_source_or_admitted_packet(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    source_before = packet_path.read_text(encoding='utf-8')

    source_collision = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=packet_path,
    )

    assert source_collision['status'] == 'invalid_json_output_path'
    assert source_collision['rejection_reasons'] == ['json_output_path_matches_source_packet_path']
    assert packet_path.read_text(encoding='utf-8') == source_before

    admitted_collision = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=tmp_path / 'admitted-packets' / 'selected-stable.json',
    )

    assert admitted_collision['status'] == 'invalid_json_output_path'
    assert admitted_collision['rejection_reasons'] == ['json_output_path_matches_admitted_packet_path']
    assert not (tmp_path / 'admitted-packets' / 'selected-stable.json').exists()


def test_controller_refuses_json_out_source_collision_before_invalid_control_returns(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    source_before = packet_path.read_text(encoding='utf-8')

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=packet_path,
        max_shadow_notional_usd=float('inf'),
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_source_packet_path']
    assert packet_path.read_text(encoding='utf-8') == source_before


def test_controller_refuses_json_out_admitted_collision_before_invalid_control_returns(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    admitted_path = tmp_path / 'admitted-packets' / 'selected-stable.json'
    _write_cfg(config_path)
    admitted_path.parent.mkdir(parents=True, exist_ok=True)
    admitted_path.write_text('{"existing": true}\n', encoding='utf-8')

    payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([packet_path]),
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=admitted_path,
        max_shadow_notional_usd=float('inf'),
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_admitted_packet_path']
    assert json.loads(admitted_path.read_text(encoding='utf-8')) == {'existing': True}


def test_controller_refuses_json_out_source_collision_before_invalid_slate_returns(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    source_before = packet_path.read_text(encoding='utf-8')
    malformed_slate = {
        'packet_type': 'wrong_packet_type',
        'packet_paths': [str(packet_path)],
        'candidate_results': [{'candidate_id': 'selected-stable', 'packet_path': str(packet_path)}],
        'built_candidate_ids': ['selected-stable'],
    }

    payload = admit_upstream_research_packets_to_shadow(
        malformed_slate,
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=packet_path,
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_source_packet_path']
    assert packet_path.read_text(encoding='utf-8') == source_before


def test_controller_refuses_json_out_source_collision_before_invalid_slate_with_scalar_packet_paths(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    source_before = packet_path.read_text(encoding='utf-8')
    malformed_slate = {
        'packet_type': 'wrong_packet_type',
        'packet_paths': str(packet_path),
    }

    payload = admit_upstream_research_packets_to_shadow(
        malformed_slate,
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=packet_path,
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_source_packet_path']
    assert packet_path.read_text(encoding='utf-8') == source_before


def test_controller_strips_malformed_source_paths_before_json_out_collision_check(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    source_before = packet_path.read_text(encoding='utf-8')
    malformed_slate = {
        'packet_type': 'wrong_packet_type',
        'packet_paths': f'  {packet_path}  ',
    }

    payload = admit_upstream_research_packets_to_shadow(
        malformed_slate,
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=packet_path,
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_source_packet_path']
    assert packet_path.read_text(encoding='utf-8') == source_before


def test_controller_harvests_dict_valued_source_paths_before_json_out_collision_check(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    source_before = packet_path.read_text(encoding='utf-8')
    malformed_slate = {
        'packet_type': 'wrong_packet_type',
        'packet_paths': {'selected-stable': f'  {packet_path}  '},
    }

    payload = admit_upstream_research_packets_to_shadow(
        malformed_slate,
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=packet_path,
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_source_packet_path']
    assert packet_path.read_text(encoding='utf-8') == source_before


def test_controller_raw_harvesting_tolerates_cyclic_malformed_path_and_id_inputs(tmp_path):
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    cycle = []
    cycle.append(cycle)
    malformed_slate = {
        'packet_type': 'wrong_packet_type',
        'packet_paths': cycle,
        'built_candidate_ids': cycle,
    }

    payload = admit_upstream_research_packets_to_shadow(
        malformed_slate,
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=tmp_path / 'controller.json',
    )

    assert payload['status'] == 'invalid_packet_slate'
    assert payload['rejection_reasons'] == ['invalid_packet_slate_contract']


def test_controller_refuses_json_out_admitted_collision_before_invalid_slate_with_missing_built_ids(tmp_path):
    packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    admitted_path = tmp_path / 'admitted-packets' / 'selected-stable.json'
    _write_cfg(config_path)
    admitted_path.parent.mkdir(parents=True, exist_ok=True)
    admitted_path.write_text('{"existing": true}\n', encoding='utf-8')
    malformed_slate = {
        'packet_type': 'wrong_packet_type',
        'candidate_results': [{'candidate_id': 'selected-stable', 'packet_path': str(packet_path)}],
    }

    payload = admit_upstream_research_packets_to_shadow(
        malformed_slate,
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=admitted_path,
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_admitted_packet_path']
    assert json.loads(admitted_path.read_text(encoding='utf-8')) == {'existing': True}


def test_controller_refuses_json_out_admitted_collision_before_invalid_slate_with_scalar_built_ids(tmp_path):
    config_path = tmp_path / 'fast-desk.yaml'
    admitted_path = tmp_path / 'admitted-packets' / 'selected-stable.json'
    _write_cfg(config_path)
    admitted_path.parent.mkdir(parents=True, exist_ok=True)
    admitted_path.write_text('{"existing": true}\n', encoding='utf-8')
    malformed_slate = {
        'packet_type': 'wrong_packet_type',
        'built_candidate_ids': 'selected-stable',
    }

    payload = admit_upstream_research_packets_to_shadow(
        malformed_slate,
        approvals=[_approval('selected-stable')],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
        json_out=admitted_path,
    )

    assert payload['status'] == 'invalid_json_output_path'
    assert payload['rejection_reasons'] == ['json_output_path_matches_admitted_packet_path']
    assert json.loads(admitted_path.read_text(encoding='utf-8')) == {'existing': True}


def test_controller_admitted_packet_is_accepted_by_shadow_runtime_guard(tmp_path):
    source_packet_path = _write_research_packet(tmp_path / 'research-packets', 'selected-stable')
    config_path = tmp_path / 'fast-desk.yaml'
    _write_cfg(config_path)
    controller_payload = admit_upstream_research_packets_to_shadow(
        _packet_slate([source_packet_path]),
        approvals=[_approval('selected-stable', notional=25.0)],
        admitted_packet_root=tmp_path / 'admitted-packets',
        shadow_config_path=config_path,
    )
    registry_path = tmp_path / 'fast-desk-shadow-candidates.yaml'
    entry = controller_payload['shadow_registry_entries'][0]
    registry_path.write_text(
        f"""candidates:
  - candidate_id: {entry['candidate_id']}
    enabled: true
    family: {entry['family']}
    config_path: {entry['config_path']}
    packet_path: {entry['packet_path']}
""",
        encoding='utf-8',
    )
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

    shadow_payload = run_fast_desk_shadow_cycle(
        registry_path=registry_path,
        json_out=tmp_path / 'fast-desk-shadow-parent-latest.json',
        provider=market,
        event_time='2026-04-30T22:45:00+00:00',
    )

    assert shadow_payload['candidate_count'] == 1
    assert shadow_payload['active_count'] == 1
    assert shadow_payload['candidates'][0]['status'] == 'evaluated'
    assert shadow_payload['candidates'][0]['packet_path'] == entry['packet_path']
