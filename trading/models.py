from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ApprovalState(StrEnum):
    PROPOSED = 'proposed'
    APPROVED = 'approved'
    REJECTED = 'rejected'


class PolicyState(StrEnum):
    PENDING = 'pending'
    ALLOWED = 'allowed'
    REJECTED = 'rejected'
    ALLOWED_WITH_WARNING = 'allow_with_warning'


class ExecutionState(StrEnum):
    PENDING = 'pending'
    SUBMITTED = 'submitted'
    SIMULATED = 'simulated'
    FILLED = 'filled'
    FAILED = 'failed'
    REJECTED = 'rejected'
    CANCELLED = 'cancelled'


@dataclass
class Signal:
    symbol: str
    signal_type: str
    strength: float
    features: dict[str, Any] = field(default_factory=dict)


@dataclass
class MarketEvent:
    symbol: str
    price: float
    event_time: str
    event_type: str = 'price_tick'
    source: str = 'polling'
    sequence: int = 0
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class TradeIntent:
    symbol: str
    side: str
    intent_type: str
    confidence: float
    reason: str
    size_notional_usd: float | None = None
    size_units: float | None = None
    expires_at: str | None = None
    approval_state: ApprovalState = ApprovalState.PROPOSED
    policy_state: PolicyState = PolicyState.PENDING
    execution_state: ExecutionState = ExecutionState.PENDING
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class PolicyDecision:
    allowed: bool
    state: PolicyState
    message: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class Position:
    symbol: str
    quantity: float
    avg_cost: float
    market_price: float | None = None
    market_value: float | None = None
    unrealized_pnl: float | None = None
    opened_at: str | None = None
    updated_at: str | None = None
