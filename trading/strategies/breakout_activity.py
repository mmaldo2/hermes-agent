from __future__ import annotations

from statistics import mean

from trading.config import TradingConfig
from trading.db import TradingDB
from trading.models import MarketEvent, Signal, TradeIntent
from trading.strategies.intraday_breakout_v1 import IntradayBreakoutV1Strategy


class BreakoutActivityStrategy(IntradayBreakoutV1Strategy):
    name = 'breakout_activity'

    def _activity_ratio(self, cfg: TradingConfig, event: MarketEvent) -> float | None:
        volumes = self.market_data.get_recent_volumes(
            event.symbol,
            cfg.intraday_engine.bar_interval,
            cfg.intraday_engine.compression_lookback_bars,
        )
        if len(volumes) < cfg.intraday_engine.compression_lookback_bars:
            return None
        current_volume = float(volumes[-1])
        baseline = mean(max(1.0, float(v)) for v in volumes[:-1]) if len(volumes) > 1 else max(1.0, current_volume)
        return (current_volume / baseline) if baseline else 0.0

    def on_market_event(self, cfg: TradingConfig, db: TradingDB, event: MarketEvent):
        if event.symbol not in (cfg.intraday_engine.event_symbols or cfg.symbols):
            return [], []
        ctx = self._build_context(cfg, db, event)
        if ctx is None:
            return [], []
        breakout_level = ctx.recent_high * (1 + cfg.intraday_engine.breakout_buffer_pct / 100.0)
        compression_ok = ctx.compression_pct <= cfg.intraday_engine.compression_threshold_pct
        trend_ok = ctx.trend_pct > 0
        breakout_ok = ctx.current_price > breakout_level
        activity_ratio = self._activity_ratio(cfg, event)
        activity_ok = activity_ratio is not None and activity_ratio >= cfg.intraday_engine.activity_ratio_threshold
        exit_decision = self._build_exit_decision(cfg, event, ctx)
        signal_type = 'watch'
        if exit_decision is not None:
            signal, intent = exit_decision
            return [signal], [intent]
        if breakout_ok and compression_ok and trend_ok and ctx.in_session and not ctx.has_position and activity_ok:
            signal_type = 'enter_long'
        elif not ctx.in_session:
            signal_type = 'out_of_session'
        elif ctx.has_position:
            signal_type = 'position_open'
        elif not compression_ok:
            signal_type = 'no_compression'
        elif not trend_ok:
            signal_type = 'trend_misaligned'
        elif not breakout_ok:
            signal_type = 'below_breakout'
        elif not activity_ok:
            signal_type = 'activity_too_low'
        signal = Signal(
            symbol=event.symbol,
            signal_type=signal_type,
            strength=ctx.trend_pct,
            features={
                'price': round(ctx.current_price, 6),
                'latest_close': round(ctx.latest_close, 6),
                'recent_high': round(ctx.recent_high, 6),
                'breakout_level': round(breakout_level, 6),
                'compression_pct': round(ctx.compression_pct, 6),
                'trend_pct': round(ctx.trend_pct, 6),
                'activity_ratio': round(activity_ratio or 0.0, 6),
                'activity_ratio_threshold': round(cfg.intraday_engine.activity_ratio_threshold, 6),
                'in_session': ctx.in_session,
                'has_position': ctx.has_position,
            },
        )
        if signal_type != 'enter_long':
            return [signal], []
        intent = TradeIntent(
            symbol=event.symbol,
            side='buy',
            intent_type='enter',
            confidence=0.72,
            reason=(
                f'breakout activity entry above {breakout_level:.4f} with compression '
                f'{ctx.compression_pct:.2f}%, trend {ctx.trend_pct:.2f}%, '
                f'activity ratio {activity_ratio:.2f}'
            ),
            size_notional_usd=cfg.intraday_engine.position_size_notional_usd,
            metadata={
                'module': self.name,
                'breakout_level': breakout_level,
                'compression_pct': ctx.compression_pct,
                'trend_pct': ctx.trend_pct,
                'activity_ratio': activity_ratio,
                'activity_ratio_threshold': cfg.intraday_engine.activity_ratio_threshold,
            },
        )
        return [signal], [intent]
