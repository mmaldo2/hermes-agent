from __future__ import annotations

from typing import Any

DEFAULT_RISK_ENVELOPE = {
    'max_notional_usd': 50.0,
    'max_open_positions': 1,
    'execution_profile': 'research_only_no_execution',
}

DEFAULT_SESSION_POLICY = {
    'name': 'us_overlap',
    'start_hour_utc': 13,
    'end_hour_utc': 20,
    'timezone': 'UTC',
}

STOP_TAKE_HOLD_EXIT = {
    'template_id': 'stop_take_hold',
    'parameters': {
        'stop_loss_pct': 1.0,
        'take_profit_pct': 3.0,
        'max_holding_bars': 8,
        'exit_on_trend_break': True,
    },
}

DEFAULT_FILTERS = [
    {
        'filter_id': 'min_trade_count',
        'parameters': {'min_trades': 30},
    },
    {
        'filter_id': 'stress_positive_required',
        'parameters': {'min_stress_avg_net_return_pct': 0.0},
    },
]

FAMILY_TEMPLATES: dict[str, dict[str, Any]] = {
    'breakout_basic': {
        'family': 'breakout_basic',
        'template_status': 'runtime_supported_seed',
        'theory_class': 'range_compression_breakout',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'breakout_basic',
            'parameters': {
                'compression_threshold_pct': 1.5,
                'breakout_buffer_pct': 0.1,
                'breakout_lookback_bars': 6,
                'compression_lookback_bars': 6,
                'trend_lookback_bars': 12,
            },
        },
        'exit_template': STOP_TAKE_HOLD_EXIT,
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'compressed_range_breakout',
            'description': 'A compressed intraday range resolves in trend direction during liquid hours.',
        },
        'expected_edge_statement': 'Compressed intraday ranges may resolve into short continuation bursts after a clean breakout.',
        'invalidation_rule': 'Reject if baseline or stress return is non-positive, trade count is thin, or breakout windows concentrate pathologically.',
        'branch_axes': ['session_policy', 'compression_threshold_pct', 'breakout_buffer_pct', 'stop_take_hold'],
    },
    'breakout_activity': {
        'family': 'breakout_activity',
        'template_status': 'runtime_supported_seed',
        'theory_class': 'activity_confirmed_breakout',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'breakout_activity',
            'parameters': {
                'compression_threshold_pct': 1.5,
                'breakout_buffer_pct': 0.0,
                'breakout_lookback_bars': 6,
                'compression_lookback_bars': 6,
                'trend_lookback_bars': 12,
                'activity_ratio_threshold': 1.0,
            },
        },
        'exit_template': STOP_TAKE_HOLD_EXIT,
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'activity_confirmed_continuation',
            'description': 'Breakout continuation is more credible when activity expands relative to recent baseline.',
        },
        'expected_edge_statement': 'Activity expansion may filter false breakouts and preserve only higher-quality continuation attempts.',
        'invalidation_rule': 'Reject if activity confirmation reduces trade count without improving stress-positive behavior.',
        'branch_axes': ['asset_cohort', 'session_policy', 'activity_ratio_threshold', 'stress_margin'],
    },
    'breakout_leadership': {
        'family': 'breakout_leadership',
        'template_status': 'research_template_only',
        'theory_class': 'market_leadership_breakout',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'breakout_leadership',
            'parameters': {
                'leader_symbol': 'BTC-USD',
                'leader_lookback_bars': 6,
                'follower_breakout_lookback_bars': 6,
                'leader_return_threshold_pct': 0.4,
                'follower_buffer_pct': 0.1,
            },
        },
        'exit_template': STOP_TAKE_HOLD_EXIT,
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'leader_follower_continuation',
            'description': 'A lead asset breaks first and followers continue after confirmation.',
        },
        'expected_edge_statement': 'Leadership confirmation may prevent forcing one parameter set to work identically across every asset.',
        'invalidation_rule': 'Reject if follower behavior remains negative after conditioning on leader confirmation.',
        'branch_axes': ['leader_symbol', 'asset_cohort', 'session_policy', 'confirmation_threshold'],
    },
    'breakout_retest': {
        'family': 'breakout_retest',
        'template_status': 'research_template_only',
        'theory_class': 'breakout_retest_continuation',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'breakout_retest',
            'parameters': {
                'compression_threshold_pct': 1.5,
                'breakout_buffer_pct': 0.1,
                'breakout_lookback_bars': 6,
                'retest_tolerance_pct': 0.2,
                'retest_max_bars': 3,
            },
        },
        'exit_template': STOP_TAKE_HOLD_EXIT,
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'breakout_retest_hold',
            'description': 'A breakout that retests and holds the prior range boundary may be less fragile than immediate chase entries.',
        },
        'expected_edge_statement': 'Waiting for a retest may reduce stressed-cost failures by improving entry quality.',
        'invalidation_rule': 'Reject if retest logic creates too few trades or fails to improve stress margin.',
        'branch_axes': ['retest_tolerance_pct', 'retest_max_bars', 'session_policy', 'stress_margin'],
    },
    'failed_breakout_reversion': {
        'family': 'failed_breakout_reversion',
        'template_status': 'research_template_only',
        'theory_class': 'failed_breakout_mean_reversion',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'failed_breakout_reversion',
            'parameters': {
                'breakout_lookback_bars': 6,
                'failure_reentry_bars': 2,
                'range_reentry_tolerance_pct': 0.15,
                'fade_confirmation_bars': 1,
            },
        },
        'exit_template': {
            'template_id': 'mean_reversion_stop_take_hold',
            'parameters': {
                'stop_loss_pct': 0.75,
                'take_profit_pct': 1.5,
                'max_holding_bars': 6,
                'exit_on_trend_break': True,
            },
        },
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'failed_breakout_fade',
            'description': 'A breakout fails and re-enters the range, creating a short mean-reversion window.',
        },
        'expected_edge_statement': 'If continuation is too fragile, failed breakouts may be the cleaner intraday structure to test.',
        'invalidation_rule': 'Reject if failed-breakout entries are dominated by adverse trend regimes or cannot survive stress costs.',
        'branch_axes': ['failure_reentry_bars', 'range_reentry_tolerance_pct', 'session_policy', 'regime_target'],
    },
    'event_shock_fade': {
        'family': 'event_shock_fade',
        'template_status': 'research_template_only',
        'theory_class': 'shock_reversion',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'event_shock_fade',
            'parameters': {
                'shock_return_threshold_pct': 1.0,
                'shock_volume_ratio_threshold': 1.5,
                'fade_wait_bars': 1,
                'reversion_target_pct': 0.6,
            },
        },
        'exit_template': {
            'template_id': 'shock_fade_stop_take_hold',
            'parameters': {
                'stop_loss_pct': 0.8,
                'take_profit_pct': 1.2,
                'max_holding_bars': 4,
                'exit_on_trend_break': True,
            },
        },
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'single_bar_shock_reversion',
            'description': 'Large intraday shocks may partially revert after the first impulse when continuation confirmation is absent.',
        },
        'expected_edge_statement': 'Shock fade tests a different thesis from breakout continuation and may explain blocked continuation attempts.',
        'invalidation_rule': 'Reject if shocks continue instead of fading or if stress costs erase the small reversion target.',
        'branch_axes': ['shock_threshold', 'fade_wait_bars', 'session_policy', 'regime_target'],
    },
    'relative_strength_continuation': {
        'family': 'relative_strength_continuation',
        'template_status': 'research_template_only',
        'theory_class': 'cross_asset_relative_strength',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'relative_strength_continuation',
            'parameters': {
                'relative_strength_lookback_bars': 8,
                'rank_threshold': 1,
                'minimum_spread_pct': 0.35,
                'confirmation_bars': 1,
            },
        },
        'exit_template': STOP_TAKE_HOLD_EXIT,
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'relative_strength_leader_continuation',
            'description': 'The strongest asset in the current cohort continues after ranking above peers by a meaningful spread.',
        },
        'expected_edge_statement': 'Asset-specific blocker patterns may indicate that cross-sectional strength selection is more appropriate than equal-symbol robustness.',
        'invalidation_rule': 'Reject if top-ranked assets do not beat cohort averages in discovery and holdout.',
        'branch_axes': ['asset_cohort', 'relative_strength_lookback_bars', 'rank_threshold', 'session_policy'],
    },
    'regime_gated_breakout': {
        'family': 'regime_gated_breakout',
        'template_status': 'research_template_only',
        'theory_class': 'regime_conditioned_breakout',
        'default_session_policy': DEFAULT_SESSION_POLICY,
        'entry_template': {
            'template_id': 'regime_gated_breakout',
            'parameters': {
                'compression_threshold_pct': 1.5,
                'breakout_buffer_pct': 0.1,
                'breakout_lookback_bars': 6,
                'allowed_regime_labels': ['compressed', 'trending'],
                'regime_lookback_bars': 24,
            },
        },
        'exit_template': STOP_TAKE_HOLD_EXIT,
        'default_filters': DEFAULT_FILTERS,
        'regime_target': {
            'label': 'regime_filtered_breakout',
            'description': 'Breakouts are only evaluated when the surrounding volatility/trend regime matches the expected edge.',
        },
        'expected_edge_statement': 'Regime gating may reduce blocker pressure from trades taken in the wrong volatility/trend state.',
        'invalidation_rule': 'Reject if regime filters only reduce sample size without improving stress-positive behavior.',
        'branch_axes': ['allowed_regime_labels', 'regime_lookback_bars', 'session_policy', 'stress_margin'],
    },
}
