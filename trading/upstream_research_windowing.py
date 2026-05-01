from __future__ import annotations

import json
from typing import Any, Sequence, TypeVar

WINDOW_PLAN_PROMOTION_BOUNDARY = 'window_plan_only_no_runtime_promotion'
DEFAULT_RESEARCH_PERIOD = '60d'
DEFAULT_DISCOVERY_FRACTION = 0.67
DEFAULT_RESEARCH_INTERVAL = '1h'

T = TypeVar('T')


def _require_non_empty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a non-empty string')
    return value.strip()


def _require_fraction(value: Any, field: str) -> float:
    try:
        fraction = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{field} must be a float in [0.0, 1.0]') from exc
    if not 0.0 <= fraction <= 1.0:
        raise ValueError(f'{field} must be in [0.0, 1.0]')
    return round(fraction, 6)


def apply_bar_fraction_window(
    rows: Sequence[T],
    *,
    start_fraction: float,
    end_fraction: float,
) -> list[T]:
    """Return the chronological slice for a research window.

    Fractions are half-open: [start_fraction, end_fraction). That lets the
    discovery end fraction equal the holdout start fraction without overlap.
    """
    start = _require_fraction(start_fraction, 'start_fraction')
    end = _require_fraction(end_fraction, 'end_fraction')
    if end < start:
        raise ValueError('end_fraction must be greater than or equal to start_fraction')
    row_count = len(rows)
    start_index = int(row_count * start)
    end_index = row_count if end == 1.0 else int(row_count * end)
    return list(rows[start_index:end_index])


def build_research_window(
    *,
    stage: str,
    interval: str = DEFAULT_RESEARCH_INTERVAL,
    period: str = DEFAULT_RESEARCH_PERIOD,
    role: str,
    bar_fraction_start: float,
    bar_fraction_end: float,
) -> dict[str, Any]:
    normalized_stage = _require_non_empty_string(stage, 'stage')
    normalized_interval = _require_non_empty_string(interval, 'interval')
    normalized_period = _require_non_empty_string(period, 'period')
    normalized_role = _require_non_empty_string(role, 'role')
    start = _require_fraction(bar_fraction_start, 'bar_fraction_start')
    end = _require_fraction(bar_fraction_end, 'bar_fraction_end')
    if end <= start:
        raise ValueError('bar_fraction_end must be greater than bar_fraction_start')
    return {
        'stage': normalized_stage,
        'name': normalized_stage,
        'interval': normalized_interval,
        'period': normalized_period,
        'bar_fraction_start': start,
        'bar_fraction_end': end,
        'artifact_suffix': f'{normalized_stage}-autoresearch',
        'role': normalized_role,
    }


def build_discovery_holdout_window_plan(
    *,
    interval: str = DEFAULT_RESEARCH_INTERVAL,
    period: str = DEFAULT_RESEARCH_PERIOD,
    discovery_fraction: float = DEFAULT_DISCOVERY_FRACTION,
) -> dict[str, Any]:
    """Return the V1 research-only discovery/holdout window contract.

    The deterministic evaluator reads one chronological bar set and splits it
    into an earlier discovery segment and later holdout segment by bar fraction.
    This keeps the candidate-search surface separate from the validation
    surface before any shadow admission decision.
    """
    split = _require_fraction(discovery_fraction, 'discovery_fraction')
    if split <= 0.0 or split >= 1.0:
        raise ValueError('discovery_fraction must be greater than 0.0 and less than 1.0')
    discovery = build_research_window(
        stage='discovery',
        interval=interval,
        period=period,
        role='candidate_search',
        bar_fraction_start=0.0,
        bar_fraction_end=split,
    )
    holdout = build_research_window(
        stage='holdout',
        interval=interval,
        period=period,
        role='out_of_sample_validation_before_shadow',
        bar_fraction_start=split,
        bar_fraction_end=1.0,
    )
    payload = {
        'packet_type': 'fast_desk_research_window_plan',
        'status': 'ready',
        'promotion_boundary': WINDOW_PLAN_PROMOTION_BOUNDARY,
        'windows': [discovery, holdout],
        'rule': 'discovery_candidates_must_pass_holdout_before_shadow',
        'shadow_admissible': False,
    }
    return json.loads(json.dumps(payload))


def holdout_window_from_plan(plan: dict[str, Any]) -> dict[str, Any]:
    for window in plan.get('windows') or []:
        if window.get('stage') == 'holdout':
            return dict(window)
    raise ValueError('window plan does not contain a holdout stage')


def discovery_window_from_plan(plan: dict[str, Any]) -> dict[str, Any]:
    for window in plan.get('windows') or []:
        if window.get('stage') == 'discovery':
            return dict(window)
    raise ValueError('window plan does not contain a discovery stage')


def apply_window_to_search_space(search_space: dict[str, Any], window: dict[str, Any]) -> dict[str, Any]:
    updated = dict(search_space)
    updated['bar_window_start_fraction'] = window['bar_fraction_start']
    updated['bar_window_end_fraction'] = window['bar_fraction_end']
    updated['research_window_stage'] = window['stage']
    return updated


__all__ = [
    'DEFAULT_DISCOVERY_FRACTION',
    'DEFAULT_RESEARCH_INTERVAL',
    'DEFAULT_RESEARCH_PERIOD',
    'WINDOW_PLAN_PROMOTION_BOUNDARY',
    'apply_bar_fraction_window',
    'apply_window_to_search_space',
    'build_discovery_holdout_window_plan',
    'build_research_window',
    'discovery_window_from_plan',
    'holdout_window_from_plan',
]
