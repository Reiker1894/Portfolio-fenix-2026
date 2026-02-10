from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from core.models import Trade, TradeTarget, TradeType


@dataclass(frozen=True)
class TradeMetrics:
    quantity: float
    risk_per_share: float
    expected_loss_usd: float
    expected_gain_usd: float
    rr_ratio: Optional[float]


@dataclass(frozen=True)
class LiveMetrics:
    live_price: Optional[float]
    unrealized_pnl_usd: Optional[float]
    distance_to_stop_usd: Optional[float]
    distance_to_stop_pct: Optional[float]
    distance_to_be_usd: Optional[float]
    distance_to_be_pct: Optional[float]
    distance_to_target_usd: Optional[float]
    distance_to_target_pct: Optional[float]


def _safe_div(num: float, den: float) -> Optional[float]:
    if den == 0:
        return None
    return num / den


def calc_quantity(capital_assigned_usd: float, entry: float) -> float:
    if entry <= 0:
        raise ValueError("entry must be > 0")
    if capital_assigned_usd <= 0:
        raise ValueError("capital_assigned_usd must be > 0")
    return capital_assigned_usd / entry


def calc_risk_per_share(trade_type: TradeType, entry: float, stop: float) -> float:
    if entry <= 0 or stop <= 0:
        raise ValueError("entry and stop must be > 0")

    if trade_type == TradeType.LONG:
        rps = entry - stop
    else:
        rps = stop - entry

    # rps must be strictly positive for a valid risk definition
    if rps <= 0:
        raise ValueError("Invalid stop placement: risk_per_share must be > 0")
    return rps


def calc_expected_loss_usd(quantity: float, risk_per_share: float) -> float:
    if quantity <= 0:
        raise ValueError("quantity must be > 0")
    if risk_per_share <= 0:
        raise ValueError("risk_per_share must be > 0")
    return quantity * risk_per_share


def calc_expected_gain_usd(
    trade_type: TradeType,
    entry: float,
    targets: Iterable[TradeTarget],
    quantity: float,
) -> float:
    """
    Weighted expected gain across multiple targets.

    Each target contributes:
        gain_per_share(target) * (quantity * size_pct)

    Where gain_per_share depends on LONG/SHORT.
    """
    if entry <= 0:
        raise ValueError("entry must be > 0")
    if quantity <= 0:
        raise ValueError("quantity must be > 0")

    total_gain = 0.0
    total_size = 0.0

    for t in targets:
        if t.size_pct <= 0 or t.size_pct > 1:
            raise ValueError("target size_pct must be in (0, 1]")
        if t.price <= 0:
            raise ValueError("target price must be > 0")

        if trade_type == TradeType.LONG:
            gps = t.price - entry
        else:
            gps = entry - t.price

        # It’s okay if a target is below entry (gps negative) — user can do that,
        # but it will reduce expected_gain and RR; we don't block here.
        total_gain += gps * (quantity * t.size_pct)
        total_size += t.size_pct

    if total_size <= 0:
        raise ValueError("At least one target with size_pct > 0 is required")

    # Optional strictness: ensure not exceeding 100% total size
    if total_size > 1.0000001:
        raise ValueError("Sum of target size_pct must be <= 1.0")

    return total_gain


def calc_trade_metrics(trade: Trade) -> TradeMetrics:
    qty = calc_quantity(trade.capital_assigned_usd, trade.entry)
    rps = calc_risk_per_share(trade.trade_type, trade.entry, trade.stop)
    exp_loss = calc_expected_loss_usd(qty, rps)

    # If no targets attached yet, expected_gain is 0 (UI should force at least one)
    exp_gain = 0.0
    if trade.targets:
        exp_gain = calc_expected_gain_usd(trade.trade_type, trade.entry, trade.targets, qty)

    rr = _safe_div(exp_gain, exp_loss)
    return TradeMetrics(
        quantity=qty,
        risk_per_share=rps,
        expected_loss_usd=exp_loss,
        expected_gain_usd=exp_gain,
        rr_ratio=rr,
    )


def calc_unrealized_pnl(trade_type: TradeType, entry: float, live_price: float, quantity: float) -> float:
    if quantity <= 0:
        raise ValueError("quantity must be > 0")
    if entry <= 0 or live_price <= 0:
        raise ValueError("entry and live_price must be > 0")

    if trade_type == TradeType.LONG:
        return (live_price - entry) * quantity
    return (entry - live_price) * quantity


def _distance_usd(trade_type: TradeType, live_price: float, level: float, quantity: float) -> float:
    """
    Signed distance in USD:
      positive means price has moved in favorable direction away from the level,
      negative means price is beyond the level in adverse direction.

    For dashboard use, we usually display absolute distances, but signed is useful for triggers.
    """
    if trade_type == TradeType.LONG:
        return (live_price - level) * quantity
    return (level - live_price) * quantity


def _distance_pct(live_price: float, level: float) -> Optional[float]:
    if live_price <= 0:
        return None
    return (live_price - level) / live_price


def calc_live_metrics(trade: Trade, live_price: Optional[float]) -> LiveMetrics:
    if live_price is None or live_price <= 0:
        return LiveMetrics(
            live_price=None,
            unrealized_pnl_usd=None,
            distance_to_stop_usd=None,
            distance_to_stop_pct=None,
            distance_to_be_usd=None,
            distance_to_be_pct=None,
            distance_to_target_usd=None,
            distance_to_target_pct=None,
        )

    qty = calc_quantity(trade.capital_assigned_usd, trade.entry)
    pnl = calc_unrealized_pnl(trade.trade_type, trade.entry, live_price, qty)

    d_stop_usd = _distance_usd(trade.trade_type, live_price, trade.stop, qty)
    d_stop_pct = _distance_pct(live_price, trade.stop)

    d_be_usd = _distance_usd(trade.trade_type, live_price, trade.be, qty)
    d_be_pct = _distance_pct(live_price, trade.be)

    # choose "final target" as the max target_name sort? For now pick the highest price target for LONG,
    # lowest price target for SHORT as a "main" reference.
    target_price = None
    if trade.targets:
        if trade.trade_type == TradeType.LONG:
            target_price = max(t.price for t in trade.targets)
        else:
            target_price = min(t.price for t in trade.targets)

    if target_price is None:
        d_t_usd = None
        d_t_pct = None
    else:
        d_t_usd = _distance_usd(trade.trade_type, live_price, target_price, qty)
        d_t_pct = _distance_pct(live_price, target_price)

    return LiveMetrics(
        live_price=live_price,
        unrealized_pnl_usd=pnl,
        distance_to_stop_usd=d_stop_usd,
        distance_to_stop_pct=d_stop_pct,
        distance_to_be_usd=d_be_usd,
        distance_to_be_pct=d_be_pct,
        distance_to_target_usd=d_t_usd,
        distance_to_target_pct=d_t_pct,
    )

