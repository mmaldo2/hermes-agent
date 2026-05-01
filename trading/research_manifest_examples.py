from __future__ import annotations

BREAKOUT_ACTIVITY_BTC_ONLY_EXAMPLE = {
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
    'expected_edge_statement': 'BTC may carry a breakout_activity edge that the BTC/ETH/SOL cross-asset sweep diluted.',
    'invalidation_rule': 'Reject if holdout stress return is non-positive or trade count falls below 30.',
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
    'parent_candidate_ids': ['breakout_activity-us_extended-comp1p5-buf0-sl1p5-tp3-hold8-size50-break6-compr6-trend12-act0p95'],
}

EXAMPLE_MANIFESTS = [BREAKOUT_ACTIVITY_BTC_ONLY_EXAMPLE]
