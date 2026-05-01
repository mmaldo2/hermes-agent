from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import os

import re

import yaml


@dataclass
class StrategyConfig:
    name: str = 'momentum_v1'
    bar_interval: str = '1d'
    lookback_bars: int = 20
    momentum_lookback: int = 5
    min_signal_return_pct: float = 3.0
    min_trend_pct: float = 1.0
    max_positions: int = 3
    max_holding_days: int = 10
    stop_loss_pct: float = 5.0
    take_profit_pct: float = 12.0


@dataclass
class RiskConfig:
    max_new_intents_per_run: int = 1
    max_open_positions: int = 3
    max_notional_per_position_usd: float = 250.0
    max_total_gross_exposure_usd: float = 750.0
    max_daily_loss_pct: float = 2.0
    market_order_max_notional_usd: float = 100.0
    cooldown_hours_per_symbol: int = 6
    allowed_order_types: list[str] = field(default_factory=lambda: ['market', 'limit'])


@dataclass
class AgentWalletConfig:
    enabled: bool = False
    provider: str = 'local_keystore'
    chain: str = 'base-sepolia'
    rpc_url: str = ''
    wallet_file: str = '~/.hermes/trading/agent-wallet.json'
    passphrase_env: str = 'HERMES_AGENT_WALLET_PASSPHRASE'
    cdp_api_key_id_env: str = 'CDP_API_KEY_ID'
    cdp_api_key_secret_env: str = 'CDP_API_KEY_SECRET'
    cdp_wallet_secret_env: str = 'CDP_WALLET_SECRET'
    evm_enabled: bool = True
    solana_enabled: bool = False
    allow_send: bool = False
    require_preview: bool = True
    max_native_transfer_eth: float = 0.0
    preview_expiry_seconds: int = 300
    allowed_recipient_addresses: list[str] = field(default_factory=list)

    @property
    def wallet_path(self) -> Path:
        return Path(os.path.expanduser(self.wallet_file)).resolve()


@dataclass
class MinaraLaneConfig:
    enabled: bool = False
    kill_switch: bool = False
    chain: str = 'solana'
    allowed_tokens: list[str] = field(default_factory=list)
    allowed_sides: list[str] = field(default_factory=lambda: ['buy', 'sell'])
    max_swap_amount: float = 0.02
    max_live_swaps_per_day: int = 5
    max_live_notional_usd_per_day: float = 5.0
    rebalance_upper_sol_weight: float = 0.65
    rebalance_lower_sol_weight: float = 0.35
    live_sell_amount_sol: float = 0.01
    live_buy_amount_usd: float = 1.0
    max_hourly_loss_usd: float = 0.75
    max_daily_loss_usd: float = 1.5
    auto_kill_on_loss_breach: bool = True
    require_dry_run_first: bool = True
    require_explicit_approval: bool = True


@dataclass
class IntradayEngineConfig:
    enabled: bool = False
    strategy_name: str = 'intraday_breakout_v1'
    event_symbols: list[str] = field(default_factory=list)
    poll_interval_seconds: int = 15
    max_events_per_run: int = 50
    bootstrap_source: str = 'polling'
    bar_interval: str = '1h'
    lookback_bars: int = 24
    breakout_lookback_bars: int = 6
    compression_lookback_bars: int = 6
    compression_threshold_pct: float = 2.5
    trend_lookback_bars: int = 12
    breakout_buffer_pct: float = 0.2
    session_start_hour_utc: int = 15
    session_end_hour_utc: int = 17
    position_size_notional_usd: float = 50.0
    activity_ratio_threshold: float = 1.0
    exit_stop_loss_pct: float = 1.5
    exit_take_profit_pct: float = 3.0
    max_holding_hours: int = 24
    exit_on_trend_break: bool = True
    live_enabled: bool = False
    live_execution_adapter: str = 'paper'
    max_live_notional_usd_per_day: float = 0.0
    max_live_intents_per_day: int = 0
    intent_ttl_seconds: int = 300
    live_symbol_token_map: dict[str, str] = field(default_factory=dict)


@dataclass
class TradingConfig:
    mode: str = 'paper'
    venue: str = 'coinbase'
    state_db_path: str = '~/.hermes/trading/trading.sqlite3'
    paper_starting_cash_usd: float = 10000.0
    paused: bool = False
    symbols: list[str] = field(default_factory=lambda: ['BTC-USD', 'ETH-USD', 'SOL-USD'])
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    agent_wallet: AgentWalletConfig = field(default_factory=AgentWalletConfig)
    minara_lane: MinaraLaneConfig = field(default_factory=MinaraLaneConfig)
    intraday_engine: IntradayEngineConfig = field(default_factory=IntradayEngineConfig)

    @property
    def db_path(self) -> Path:
        return Path(os.path.expanduser(self.state_db_path)).resolve()


def _ensure_bool(value: Any, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    raise ValueError(f'{field_name} must be a boolean')


def _normalize_address_value(value: Any) -> str:
    if isinstance(value, int):
        return f"0x{value:040x}"
    return str(value).strip().lower()


def load_trading_config(path: str | Path) -> TradingConfig:
    with open(path, encoding='utf-8') as f:
        raw = yaml.safe_load(f) or {}

    raw_agent_wallet = raw.get('agent_wallet') or {}
    raw_minara_lane = raw.get('minara_lane') or {}
    raw_intraday_engine = raw.get('intraday_engine') or {}
    cfg = TradingConfig(
        mode=str(raw.get('mode', 'paper')).strip().lower(),
        venue=str(raw.get('venue', 'coinbase')).strip().lower(),
        state_db_path=str(raw.get('state_db_path', '~/.hermes/trading/trading.sqlite3')).strip(),
        paper_starting_cash_usd=float(raw.get('paper_starting_cash_usd', 10000.0) or 10000.0),
        paused=_ensure_bool(raw.get('paused', False), 'paused'),
        symbols=[str(x).strip().upper() for x in raw.get('symbols', []) if str(x).strip()],
        strategy=StrategyConfig(**(raw.get('strategy') or {})),
        risk=RiskConfig(**(raw.get('risk') or {})),
        agent_wallet=AgentWalletConfig(
            enabled=_ensure_bool(raw_agent_wallet.get('enabled', False), 'agent_wallet.enabled'),
            provider=str(raw_agent_wallet.get('provider', 'local_keystore')).strip().lower(),
            chain=str(raw_agent_wallet.get('chain', 'base-sepolia')).strip().lower(),
            rpc_url=str(raw_agent_wallet.get('rpc_url', '')).strip(),
            wallet_file=str(raw_agent_wallet.get('wallet_file', '~/.hermes/trading/agent-wallet.json')).strip(),
            passphrase_env=str(raw_agent_wallet.get('passphrase_env', 'HERMES_AGENT_WALLET_PASSPHRASE')).strip() or 'HERMES_AGENT_WALLET_PASSPHRASE',
            cdp_api_key_id_env=str(raw_agent_wallet.get('cdp_api_key_id_env', 'CDP_API_KEY_ID')).strip() or 'CDP_API_KEY_ID',
            cdp_api_key_secret_env=str(raw_agent_wallet.get('cdp_api_key_secret_env', 'CDP_API_KEY_SECRET')).strip() or 'CDP_API_KEY_SECRET',
            cdp_wallet_secret_env=str(raw_agent_wallet.get('cdp_wallet_secret_env', 'CDP_WALLET_SECRET')).strip() or 'CDP_WALLET_SECRET',
            evm_enabled=_ensure_bool(raw_agent_wallet.get('evm_enabled', True), 'agent_wallet.evm_enabled'),
            solana_enabled=_ensure_bool(raw_agent_wallet.get('solana_enabled', False), 'agent_wallet.solana_enabled'),
            allow_send=_ensure_bool(raw_agent_wallet.get('allow_send', False), 'agent_wallet.allow_send'),
            require_preview=_ensure_bool(raw_agent_wallet.get('require_preview', True), 'agent_wallet.require_preview'),
            max_native_transfer_eth=float(raw_agent_wallet.get('max_native_transfer_eth', 0.0) or 0.0),
            preview_expiry_seconds=int(raw_agent_wallet.get('preview_expiry_seconds', 300) or 300),
            allowed_recipient_addresses=[_normalize_address_value(x) for x in raw_agent_wallet.get('allowed_recipient_addresses', []) if str(x).strip()],
        ),
        minara_lane=MinaraLaneConfig(
            enabled=_ensure_bool(raw_minara_lane.get('enabled', False), 'minara_lane.enabled'),
            kill_switch=_ensure_bool(raw_minara_lane.get('kill_switch', False), 'minara_lane.kill_switch'),
            chain=str(raw_minara_lane.get('chain', 'solana')).strip().lower(),
            allowed_tokens=[str(x).strip() for x in raw_minara_lane.get('allowed_tokens', []) if str(x).strip()],
            allowed_sides=[str(x).strip().lower() for x in raw_minara_lane.get('allowed_sides', ['buy', 'sell']) if str(x).strip()],
            max_swap_amount=float(raw_minara_lane.get('max_swap_amount', 0.02) or 0.02),
            max_live_swaps_per_day=int(raw_minara_lane.get('max_live_swaps_per_day', 5) or 5),
            max_live_notional_usd_per_day=float(raw_minara_lane.get('max_live_notional_usd_per_day', 5.0) or 5.0),
            rebalance_upper_sol_weight=float(raw_minara_lane.get('rebalance_upper_sol_weight', 0.65) or 0.65),
            rebalance_lower_sol_weight=float(raw_minara_lane.get('rebalance_lower_sol_weight', 0.35) or 0.35),
            live_sell_amount_sol=float(raw_minara_lane.get('live_sell_amount_sol', 0.01) or 0.01),
            live_buy_amount_usd=float(raw_minara_lane.get('live_buy_amount_usd', 1.0) or 1.0),
            max_hourly_loss_usd=float(raw_minara_lane.get('max_hourly_loss_usd', 0.75) or 0.75),
            max_daily_loss_usd=float(raw_minara_lane.get('max_daily_loss_usd', 1.5) or 1.5),
            auto_kill_on_loss_breach=_ensure_bool(raw_minara_lane.get('auto_kill_on_loss_breach', True), 'minara_lane.auto_kill_on_loss_breach'),
            require_dry_run_first=_ensure_bool(raw_minara_lane.get('require_dry_run_first', True), 'minara_lane.require_dry_run_first'),
            require_explicit_approval=_ensure_bool(raw_minara_lane.get('require_explicit_approval', True), 'minara_lane.require_explicit_approval'),
        ),
        intraday_engine=IntradayEngineConfig(
            enabled=_ensure_bool(raw_intraday_engine.get('enabled', False), 'intraday_engine.enabled'),
            strategy_name=str(raw_intraday_engine.get('strategy_name', 'intraday_breakout_v1')).strip().lower() or 'intraday_breakout_v1',
            event_symbols=[str(x).strip().upper() for x in raw_intraday_engine.get('event_symbols', []) if str(x).strip()],
            poll_interval_seconds=int(raw_intraday_engine.get('poll_interval_seconds', 15) or 15),
            max_events_per_run=int(raw_intraday_engine.get('max_events_per_run', 50) or 50),
            bootstrap_source=str(raw_intraday_engine.get('bootstrap_source', 'polling')).strip().lower() or 'polling',
            bar_interval=str(raw_intraday_engine.get('bar_interval', '1h')).strip().lower() or '1h',
            lookback_bars=int(raw_intraday_engine.get('lookback_bars', 24) or 24),
            breakout_lookback_bars=int(raw_intraday_engine.get('breakout_lookback_bars', 6) or 6),
            compression_lookback_bars=int(raw_intraday_engine.get('compression_lookback_bars', 6) or 6),
            compression_threshold_pct=float(raw_intraday_engine.get('compression_threshold_pct', 2.5) or 2.5),
            trend_lookback_bars=int(raw_intraday_engine.get('trend_lookback_bars', 12) or 12),
            breakout_buffer_pct=float(raw_intraday_engine.get('breakout_buffer_pct', 0.2) or 0.2),
            session_start_hour_utc=int(raw_intraday_engine.get('session_start_hour_utc', 15) or 15),
            session_end_hour_utc=int(raw_intraday_engine.get('session_end_hour_utc', 17) or 17),
            position_size_notional_usd=float(raw_intraday_engine.get('position_size_notional_usd', 50.0) or 50.0),
            activity_ratio_threshold=float(raw_intraday_engine.get('activity_ratio_threshold', 1.0) or 1.0),
            exit_stop_loss_pct=float(raw_intraday_engine.get('exit_stop_loss_pct', 1.5)),
            exit_take_profit_pct=float(raw_intraday_engine.get('exit_take_profit_pct', 3.0)),
            max_holding_hours=int(raw_intraday_engine.get('max_holding_hours', 24)),
            exit_on_trend_break=_ensure_bool(raw_intraday_engine.get('exit_on_trend_break', True), 'intraday_engine.exit_on_trend_break'),
            live_enabled=_ensure_bool(raw_intraday_engine.get('live_enabled', False), 'intraday_engine.live_enabled'),
            live_execution_adapter=str(raw_intraday_engine.get('live_execution_adapter', 'paper')).strip().lower() or 'paper',
            max_live_notional_usd_per_day=float(raw_intraday_engine.get('max_live_notional_usd_per_day', 0.0) or 0.0),
            max_live_intents_per_day=int(raw_intraday_engine.get('max_live_intents_per_day', 0) or 0),
            intent_ttl_seconds=int(raw_intraday_engine.get('intent_ttl_seconds', 300) or 300),
            live_symbol_token_map={str(k).strip().upper(): str(v).strip() for k, v in (raw_intraday_engine.get('live_symbol_token_map') or {}).items() if str(k).strip() and str(v).strip()},
        ),
    )
    validate_trading_config(cfg)
    return cfg


_ETH_ADDRESS_RE = re.compile(r'^0x[a-f0-9]{40}$')


def validate_trading_config(cfg: TradingConfig) -> None:
    if cfg.mode not in {'paper', 'live'}:
        raise ValueError('mode must be paper or live')
    if cfg.venue != 'coinbase':
        raise ValueError('v1 only supports coinbase venue')
    if not cfg.symbols:
        raise ValueError('symbols must not be empty')
    if cfg.risk.max_open_positions <= 0:
        raise ValueError('max_open_positions must be positive')
    if cfg.paper_starting_cash_usd < 0:
        raise ValueError('paper_starting_cash_usd must be non-negative')
    if cfg.risk.max_notional_per_position_usd <= 0:
        raise ValueError('max_notional_per_position_usd must be positive')
    if any(order_type not in {'market', 'limit'} for order_type in cfg.risk.allowed_order_types):
        raise ValueError('allowed_order_types must be market and/or limit')
    if cfg.agent_wallet.provider not in {'local_keystore', 'cdp_server_v2'}:
        raise ValueError('agent_wallet.provider must be local_keystore or cdp_server_v2')
    if cfg.agent_wallet.chain not in {'base-sepolia', 'base-mainnet'}:
        raise ValueError('agent_wallet.chain must be base-sepolia or base-mainnet')
    if cfg.agent_wallet.provider == 'cdp_server_v2' and not (cfg.agent_wallet.evm_enabled or cfg.agent_wallet.solana_enabled):
        raise ValueError('cdp_server_v2 requires evm_enabled and/or solana_enabled')
    if cfg.agent_wallet.max_native_transfer_eth < 0:
        raise ValueError('agent_wallet.max_native_transfer_eth must be non-negative')
    if cfg.agent_wallet.preview_expiry_seconds <= 0:
        raise ValueError('agent_wallet.preview_expiry_seconds must be positive')
    for address in cfg.agent_wallet.allowed_recipient_addresses:
        if not _ETH_ADDRESS_RE.match(address):
            raise ValueError('agent_wallet.allowed_recipient_addresses must contain valid EVM addresses')
    if cfg.minara_lane.chain not in {'solana'}:
        raise ValueError('minara_lane.chain must currently be solana')
    if cfg.minara_lane.max_swap_amount <= 0:
        raise ValueError('minara_lane.max_swap_amount must be positive')
    if cfg.minara_lane.max_live_swaps_per_day <= 0:
        raise ValueError('minara_lane.max_live_swaps_per_day must be positive')
    if cfg.minara_lane.max_live_notional_usd_per_day <= 0:
        raise ValueError('minara_lane.max_live_notional_usd_per_day must be positive')
    if not (0 < cfg.minara_lane.rebalance_lower_sol_weight < cfg.minara_lane.rebalance_upper_sol_weight < 1):
        raise ValueError('minara_lane rebalance weights must satisfy 0 < lower < upper < 1')
    if cfg.minara_lane.live_sell_amount_sol <= 0:
        raise ValueError('minara_lane.live_sell_amount_sol must be positive')
    if cfg.minara_lane.live_buy_amount_usd <= 0:
        raise ValueError('minara_lane.live_buy_amount_usd must be positive')
    if cfg.minara_lane.max_hourly_loss_usd <= 0:
        raise ValueError('minara_lane.max_hourly_loss_usd must be positive')
    if cfg.minara_lane.max_daily_loss_usd <= 0:
        raise ValueError('minara_lane.max_daily_loss_usd must be positive')
    if any(side not in {'buy', 'sell'} for side in cfg.minara_lane.allowed_sides):
        raise ValueError('minara_lane.allowed_sides must be buy and/or sell')
    if cfg.intraday_engine.poll_interval_seconds <= 0:
        raise ValueError('intraday_engine.poll_interval_seconds must be positive')
    if cfg.intraday_engine.max_events_per_run <= 0:
        raise ValueError('intraday_engine.max_events_per_run must be positive')
    if cfg.intraday_engine.bootstrap_source not in {'polling'}:
        raise ValueError('intraday_engine.bootstrap_source must currently be polling')
    if cfg.intraday_engine.strategy_name not in {'intraday_breakout_v1', 'breakout_activity', 'null_event_strategy'}:
        raise ValueError('intraday_engine.strategy_name must be intraday_breakout_v1, breakout_activity, or null_event_strategy')
    if cfg.intraday_engine.live_execution_adapter not in {'paper', 'minara'}:
        raise ValueError('intraday_engine.live_execution_adapter must be paper or minara')
    if cfg.intraday_engine.lookback_bars <= 0:
        raise ValueError('intraday_engine.lookback_bars must be positive')
    if cfg.intraday_engine.breakout_lookback_bars <= 1:
        raise ValueError('intraday_engine.breakout_lookback_bars must be greater than 1')
    if cfg.intraday_engine.compression_lookback_bars <= 1:
        raise ValueError('intraday_engine.compression_lookback_bars must be greater than 1')
    if cfg.intraday_engine.trend_lookback_bars <= 1:
        raise ValueError('intraday_engine.trend_lookback_bars must be greater than 1')
    if cfg.intraday_engine.compression_threshold_pct <= 0:
        raise ValueError('intraday_engine.compression_threshold_pct must be positive')
    if cfg.intraday_engine.breakout_buffer_pct < 0:
        raise ValueError('intraday_engine.breakout_buffer_pct must be non-negative')
    if not (0 <= cfg.intraday_engine.session_start_hour_utc <= 23):
        raise ValueError('intraday_engine.session_start_hour_utc must be between 0 and 23')
    if not (1 <= cfg.intraday_engine.session_end_hour_utc <= 24):
        raise ValueError('intraday_engine.session_end_hour_utc must be between 1 and 24')
    if cfg.intraday_engine.position_size_notional_usd <= 0:
        raise ValueError('intraday_engine.position_size_notional_usd must be positive')
    if cfg.intraday_engine.activity_ratio_threshold <= 0:
        raise ValueError('intraday_engine.activity_ratio_threshold must be positive')
    if cfg.intraday_engine.exit_stop_loss_pct <= 0:
        raise ValueError('intraday_engine.exit_stop_loss_pct must be positive')
    if cfg.intraday_engine.exit_take_profit_pct <= 0:
        raise ValueError('intraday_engine.exit_take_profit_pct must be positive')
    if cfg.intraday_engine.max_holding_hours <= 0:
        raise ValueError('intraday_engine.max_holding_hours must be positive')
    if cfg.intraday_engine.intent_ttl_seconds <= 0:
        raise ValueError('intraday_engine.intent_ttl_seconds must be positive')
    if cfg.mode == 'live':
        if not cfg.intraday_engine.live_enabled:
            raise ValueError('live mode requires intraday_engine.live_enabled=true')
        if cfg.intraday_engine.max_live_notional_usd_per_day <= 0:
            raise ValueError('live mode requires positive intraday_engine.max_live_notional_usd_per_day')
        if cfg.intraday_engine.max_live_intents_per_day <= 0:
            raise ValueError('live mode requires positive intraday_engine.max_live_intents_per_day')
        if cfg.intraday_engine.live_execution_adapter != 'minara':
            raise ValueError('live mode currently supports only intraday_engine.live_execution_adapter=minara')
        if not cfg.intraday_engine.live_symbol_token_map:
            raise ValueError('live mode requires intraday_engine.live_symbol_token_map')
