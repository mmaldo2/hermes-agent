from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from statistics import mean

from trading.config import TradingConfig
from trading.db import TradingDB
from trading.market_data import MarketDataProvider, YFinanceMarketData
from trading.models import MarketEvent, Signal, TradeIntent


@dataclass
class BreakoutContext:
    current_price: float
    latest_close: float
    recent_high: float
    compression_pct: float
    trend_pct: float
    trend_avg: float
    in_session: bool
    has_position: bool
    position_qty: float = 0.0
    position_avg_cost: float | None = None
    position_opened_at: str | None = None


class IntradayBreakoutV1Strategy:
    name = 'intraday_breakout_v1'

    def __init__(self, market_data: MarketDataProvider | None = None):
        self.market_data = market_data or YFinanceMarketData()

    def _in_session(self, event: MarketEvent, cfg: TradingConfig) -> bool:
        hour = datetime.fromisoformat(event.event_time).hour
        start = cfg.intraday_engine.session_start_hour_utc
        end = cfg.intraday_engine.session_end_hour_utc
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end

    def _build_context(self, cfg: TradingConfig, db: TradingDB, event: MarketEvent) -> BreakoutContext | None:
        closes = self.market_data.get_recent_closes(event.symbol, cfg.intraday_engine.bar_interval, cfg.intraday_engine.lookback_bars)
        needed = max(cfg.intraday_engine.breakout_lookback_bars + 2, cfg.intraday_engine.compression_lookback_bars + 2, cfg.intraday_engine.trend_lookback_bars + 1)
        if len(closes) < needed:
            return None
        prior_closes = closes[:-1]
        breakout_window = prior_closes[-cfg.intraday_engine.breakout_lookback_bars :]
        compression_window = prior_closes[-cfg.intraday_engine.compression_lookback_bars :]
        trend_window = prior_closes[-cfg.intraday_engine.trend_lookback_bars :]
        recent_high = max(breakout_window)
        compression_low = min(compression_window)
        compression_pct = ((recent_high - compression_low) / compression_low) * 100 if compression_low else 0.0
        trend_avg = mean(trend_window)
        trend_pct = ((event.price / trend_avg) - 1) * 100 if trend_avg else 0.0
        position = db.fetchone('SELECT quantity, avg_cost, opened_at FROM positions WHERE symbol=? AND ABS(quantity) > 0.0000001', (event.symbol,))
        has_position = position is not None
        return BreakoutContext(
            current_price=float(event.price),
            latest_close=float(closes[-1]),
            recent_high=float(recent_high),
            compression_pct=float(compression_pct),
            trend_pct=float(trend_pct),
            trend_avg=float(trend_avg),
            in_session=self._in_session(event, cfg),
            has_position=has_position,
            position_qty=abs(float(position['quantity'])) if position is not None else 0.0,
            position_avg_cost=float(position['avg_cost']) if position is not None else None,
            position_opened_at=str(position['opened_at']) if position is not None and position['opened_at'] else None,
        )

    def _build_exit_decision(self, cfg: TradingConfig, event: MarketEvent, ctx: BreakoutContext):
        if not ctx.has_position or not ctx.position_qty or ctx.position_avg_cost is None:
            return None
        pnl_pct = ((ctx.current_price / ctx.position_avg_cost) - 1) * 100 if ctx.position_avg_cost else 0.0
        holding_hours = 0.0
        if ctx.position_opened_at:
            holding_hours = max(
                0.0,
                (datetime.fromisoformat(event.event_time) - datetime.fromisoformat(ctx.position_opened_at)).total_seconds() / 3600.0,
            )
        trend_broken = ctx.latest_close < ctx.trend_avg
        exit_reason = None
        if pnl_pct <= -cfg.intraday_engine.exit_stop_loss_pct:
            exit_reason = 'stop_loss'
        elif pnl_pct >= cfg.intraday_engine.exit_take_profit_pct:
            exit_reason = 'take_profit'
        elif holding_hours >= cfg.intraday_engine.max_holding_hours:
            exit_reason = 'max_holding_hours'
        elif cfg.intraday_engine.exit_on_trend_break and trend_broken:
            exit_reason = 'trend_break'
        if exit_reason is None:
            return None
        signal = Signal(
            symbol=event.symbol,
            signal_type='exit_long',
            strength=pnl_pct,
            features={
                'price': round(ctx.current_price, 6),
                'latest_close': round(ctx.latest_close, 6),
                'trend_avg': round(ctx.trend_avg, 6),
                'trend_pct': round(ctx.trend_pct, 6),
                'pnl_pct': round(pnl_pct, 6),
                'holding_hours': round(holding_hours, 6),
                'exit_reason': exit_reason,
                'has_position': ctx.has_position,
            },
        )
        intent = TradeIntent(
            symbol=event.symbol,
            side='sell',
            intent_type='exit',
            confidence=0.8,
            reason=(
                f'intraday exit {exit_reason} at {ctx.current_price:.4f}; '
                f'pnl {pnl_pct:.2f}% holding {holding_hours:.2f}h trend {ctx.trend_pct:.2f}%'
            ),
            size_units=ctx.position_qty,
            metadata={
                'module': self.name,
                'exit_reason': exit_reason,
                'pnl_pct': pnl_pct,
                'holding_hours': holding_hours,
                'trend_pct': ctx.trend_pct,
                'latest_close': ctx.latest_close,
                'trend_avg': ctx.trend_avg,
            },
        )
        return signal, intent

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
        exit_decision = self._build_exit_decision(cfg, event, ctx)
        signal_type = 'watch'
        if exit_decision is not None:
            signal, intent = exit_decision
            return [signal], [intent]
        if breakout_ok and compression_ok and trend_ok and ctx.in_session and not ctx.has_position:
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
            confidence=0.7,
            reason=(
                f'intraday breakout above {breakout_level:.4f} after compression '
                f'{ctx.compression_pct:.2f}% with trend {ctx.trend_pct:.2f}%'
            ),
            size_notional_usd=cfg.intraday_engine.position_size_notional_usd,
            metadata={
                'module': self.name,
                'breakout_level': breakout_level,
                'compression_pct': ctx.compression_pct,
                'trend_pct': ctx.trend_pct,
            },
        )
        return [signal], [intent]
