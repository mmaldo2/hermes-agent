import json

import pytest
import yaml
from jsonschema import Draft202012Validator

from trading.research_manifest import (
    MANIFEST_SCHEMA_VERSION,
    PROMOTION_BOUNDARY,
    ResearchManifestValidationError,
    load_manifest_schema,
    load_research_manifest,
    validate_research_manifest,
    write_research_manifest,
)
from trading.research_manifest_examples import BREAKOUT_ACTIVITY_BTC_ONLY_EXAMPLE


def _valid_manifest(**overrides):
    manifest = {
        'candidate_id': 'btc-breakout-activity-theory-001',
        'family': 'breakout_activity',
        'universe': ['BTC-USD'],
        'session_policy': {
            'name': 'us_extended',
            'start_hour_utc': 13,
            'end_hour_utc': 22,
            'timezone': 'UTC',
        },
        'entry_template': {
            'template_id': 'breakout_activity',
            'parameters': {
                'compression_threshold_pct': 1.5,
                'breakout_buffer_pct': 0.0,
                'breakout_lookback_bars': 6,
                'compression_lookback_bars': 6,
                'trend_lookback_bars': 12,
                'activity_ratio_threshold': 0.95,
            },
        },
        'exit_template': {
            'template_id': 'stop_take_hold',
            'parameters': {
                'stop_loss_pct': 1.5,
                'take_profit_pct': 3.0,
                'max_holding_bars': 8,
                'exit_on_trend_break': True,
            },
        },
        'filters': [
            {
                'filter_id': 'min_trade_count',
                'parameters': {'min_trades': 40},
            }
        ],
        'regime_target': {
            'label': 'intraday_breakout_continuation',
            'description': 'Compressed range resolving with activity confirmation during liquid US hours.',
        },
        'expected_edge_statement': 'BTC may carry the breakout_activity edge that the cross-asset sweep diluted.',
        'invalidation_rule': 'Reject if holdout stress return is non-positive or trade count collapses below 30.',
        'risk_envelope': {
            'max_notional_usd': 50.0,
            'max_open_positions': 1,
            'execution_profile': 'paper_research_only',
        },
        'generation_source': {
            'type': 'blocker_mining',
            'source_artifact': 'fast-desk-autoresearch-latest.json',
            'source_blockers': ['negative_asset_average'],
        },
        'parent_candidate_ids': ['blocked-cross-asset-top-1'],
    }
    manifest.update(overrides)
    return manifest


def test_validate_manifest_accepts_roadmap_required_fields_and_adds_contract_metadata():
    manifest = _valid_manifest()

    normalized = validate_research_manifest(manifest)

    assert normalized is not manifest
    assert normalized['manifest_version'] == MANIFEST_SCHEMA_VERSION
    assert normalized['promotion_boundary'] == PROMOTION_BOUNDARY
    assert normalized['candidate_id'] == 'btc-breakout-activity-theory-001'
    assert normalized['family'] == 'breakout_activity'
    assert normalized['universe'] == ['BTC-USD']
    assert normalized['session_policy']['start_hour_utc'] == 13
    assert normalized['entry_template']['template_id'] == 'breakout_activity'
    assert normalized['exit_template']['template_id'] == 'stop_take_hold'
    assert normalized['generation_source']['type'] == 'blocker_mining'
    assert normalized['parent_candidate_ids'] == ['blocked-cross-asset-top-1']


def test_manifest_loader_round_trips_json_and_creates_parent_directory(tmp_path):
    path = tmp_path / 'nested' / 'manifest.json'

    written = write_research_manifest(_valid_manifest(), path)
    loaded = load_research_manifest(path)

    assert path.exists()
    assert loaded == written
    raw = json.loads(path.read_text(encoding='utf-8'))
    assert raw['manifest_version'] == MANIFEST_SCHEMA_VERSION
    assert raw['promotion_boundary'] == PROMOTION_BOUNDARY


def test_manifest_loader_supports_yaml_artifacts(tmp_path):
    path = tmp_path / 'manifest.yaml'
    path.write_text(yaml.safe_dump(_valid_manifest()), encoding='utf-8')

    loaded = load_research_manifest(path)

    assert loaded['candidate_id'] == 'btc-breakout-activity-theory-001'
    assert loaded['promotion_boundary'] == PROMOTION_BOUNDARY


def test_validate_manifest_rejects_missing_roadmap_required_field():
    manifest = _valid_manifest()
    del manifest['expected_edge_statement']

    with pytest.raises(ResearchManifestValidationError, match='expected_edge_statement'):
        validate_research_manifest(manifest)


def test_validate_manifest_rejects_executable_hot_path_fields():
    manifest = _valid_manifest(
        entry_template={
            'template_id': 'breakout_activity',
            'python_code': 'def generate_signal(event): return BUY',
            'parameters': {},
        }
    )

    with pytest.raises(ResearchManifestValidationError, match='python_code'):
        validate_research_manifest(manifest)


def test_validate_manifest_rejects_runtime_config_mutation_fields():
    manifest = _valid_manifest(runtime_config_path='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml')

    with pytest.raises(ResearchManifestValidationError, match='runtime_config_path'):
        validate_research_manifest(manifest)


def test_validate_manifest_rejects_camel_case_runtime_mutation_fields():
    manifest = _valid_manifest(runtimeConfigPath='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml')

    with pytest.raises(ResearchManifestValidationError, match='runtimeConfigPath'):
        validate_research_manifest(manifest)


def test_validate_manifest_rejects_unbounded_or_live_risk_envelope():
    with pytest.raises(ResearchManifestValidationError, match='execution_profile'):
        validate_research_manifest(_valid_manifest(risk_envelope={'max_notional_usd': 50.0, 'max_open_positions': 1, 'execution_profile': 'live'}))

    with pytest.raises(ResearchManifestValidationError, match='max_notional_usd'):
        validate_research_manifest(_valid_manifest(risk_envelope={'max_notional_usd': 1000.0, 'max_open_positions': 1, 'execution_profile': 'research_only_no_execution'}))

    with pytest.raises(ResearchManifestValidationError, match='max_open_positions'):
        validate_research_manifest(_valid_manifest(risk_envelope={'max_notional_usd': 50.0, 'max_open_positions': 10, 'execution_profile': 'research_only_no_execution'}))


def test_validate_manifest_rejects_numeric_string_risk_values():
    with pytest.raises(ResearchManifestValidationError, match='max_notional_usd'):
        validate_research_manifest(_valid_manifest(risk_envelope={'max_notional_usd': '50', 'max_open_positions': 1, 'execution_profile': 'research_only_no_execution'}))


def test_validate_manifest_rejects_unknown_top_level_fields_outside_metadata():
    with pytest.raises(ResearchManifestValidationError, match='unknown top-level field'):
        validate_research_manifest(_valid_manifest(operator_note='keep this extra field bounded'))

    normalized = validate_research_manifest(_valid_manifest(metadata={'operator_note': 'bounded free-form note'}))
    assert normalized['metadata'] == {'operator_note': 'bounded free-form note'}


def test_validate_manifest_rejects_family_template_mismatch():
    manifest = _valid_manifest(entry_template={'template_id': 'event_shock_fade', 'parameters': {}})

    with pytest.raises(ResearchManifestValidationError, match='entry_template.template_id'):
        validate_research_manifest(manifest)


def test_json_schema_matches_loader_boundaries_for_runtime_and_risk_fields():
    validator = Draft202012Validator(load_manifest_schema())

    invalid_manifests = [
        _valid_manifest(runtimeConfigPath='/mnt/c/Users/marcu/.hermes/trading/fast-desk.yaml'),
        _valid_manifest(universe=['']),
        _valid_manifest(risk_envelope={}),
        _valid_manifest(risk_envelope={'max_notional_usd': 1000.0, 'max_open_positions': 1, 'execution_profile': 'research_only_no_execution'}),
        _valid_manifest(risk_envelope={'max_notional_usd': '50', 'max_open_positions': 1, 'execution_profile': 'research_only_no_execution'}),
        _valid_manifest(operator_note='unknown top-level field'),
        _valid_manifest(filters=[{'filter_id': 'nested-runtime-path', 'parameters': {'runtimeConfigPath': '/tmp/runtime.yaml'}}]),
        _valid_manifest(metadata={'nested': {'entrypoint': 'trading.intraday_autoresearch.run_autoresearch'}}),
        _valid_manifest(metadata={'nested': {'runtime.config.path': '/tmp/runtime.yaml'}}),
        _valid_manifest(metadata={'nested': {'python code': 'return BUY'}}),
    ]

    for manifest in invalid_manifests:
        assert list(validator.iter_errors(manifest)), manifest


def test_example_manifest_matches_the_roadmap_contract():
    normalized = validate_research_manifest(BREAKOUT_ACTIVITY_BTC_ONLY_EXAMPLE)

    assert normalized['family'] == 'breakout_activity'
    assert normalized['generation_source']['type'] == 'blocker_mining'
    assert 'expected_edge_statement' in normalized
    assert normalized['promotion_boundary'] == PROMOTION_BOUNDARY
