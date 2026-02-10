from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional

from core.calculations import calc_trade_metrics
from core.models import (
    AssetClass,
    MarketMode,
    Settings,
    Trade,
    TradeSource,
    TradeStatus,
)


@dataclass(frozen=True)
class ValidationResult:
    errors: List[str]
    warnings: List[str]
    locks: List[str]  # UI locks / reasons


def validate_trade_setup(trade: Trade, settings: Settings) -> ValidationResult:
    """
    Validates a single trade as a setup (PLANNED) before saving or entering.

    Hard errors block save/enter.
    Warnings allow but should show prominently.
    Locks are UI-related constraints (e.g., Daniel edits), returned for convenience.
    """
    errors: List[str] = []
    warnings: List[str] = []
    locks: List[str] = []

    # Basic numeric sanity already enforced by Pydantic, but we keep safety checks.
    try:
        m = calc_trade_metrics(trade)
    except Exception as e:
        errors.append(f"Calculation error: {e}")
        return ValidationResult(errors=errors, warnings=warnings, locks=locks)

    # Rule 1: max risk per trade
    max_loss = settings.risk_per_trade_pct * settings.initial_margin_usd
    if m.expected_loss_usd > max_loss + 1e-9:
        errors.append(
            f"Max risk per trade exceeded: expected_loss={m.expected_loss_usd:.2f} > "
            f"{settings.risk_per_trade_pct:.0%} of margin ({max_loss:.2f})."
        )

    # Multi-target sanity: ideally at least one target for a trade
    if not trade.targets:
        warnings.append("No targets defined yet. RR and expected gain will be incomplete.")

    # Rule 7: crypto exposure checked at portfolio level; warn here only.
    if trade.asset_class == AssetClass.CRYPTO:
        warnings.append("Crypto trade: will be validated against portfolio crypto exposure limits.")

    # Rule 8: Daniel strictness (edit locks apply after entered=True, handled elsewhere)
    if trade.source == TradeSource.DANIEL and trade.entered:
        locks.append("DANIEL_LOCK_AFTER_ENTERED")

    return ValidationResult(errors=errors, warnings=warnings, locks=locks)


def compute_portfolio_gross_exposure_usd(trades: Iterable[Trade]) -> float:
    return sum(t.capital_assigned_usd for t in trades if t.status in (TradeStatus.ACTIVE, TradeStatus.BE))


def compute_portfolio_open_risk_usd(trades: Iterable[Trade], settings: Settings) -> float:
    """
    Open risk = sum(expected_loss) for ACTIVE/BE trades.
    If a trade is status BE, we assume risk is reduced; but whether it's truly 0 depends on stop.
    For MVP: keep it as computed by stop/entry.
    """
    total = 0.0
    for t in trades:
        if t.status in (TradeStatus.ACTIVE, TradeStatus.BE):
            m = calc_trade_metrics(t)
            total += m.expected_loss_usd
    return total


def compute_portfolio_unrealized_pnl_usd(trades: Iterable[Trade], live_prices: dict[str, float]) -> float:
    """
    Unrealized PnL needs live prices. We'll compute later in portfolio module,
    but for unlock logic we only need the aggregate.
    """
    total = 0.0
    for t in trades:
        if t.status in (TradeStatus.ACTIVE, TradeStatus.BE) and t.ticker in live_prices:
            from core.calculations import calc_quantity, calc_unrealized_pnl

            qty = calc_quantity(t.capital_assigned_usd, t.entry)
            total += calc_unrealized_pnl(t.trade_type, t.entry, live_prices[t.ticker], qty)
    return total


def compute_realized_pnl_usd(trades: Iterable[Trade]) -> float:
    total = 0.0
    for t in trades:
        if t.status == TradeStatus.CLOSED and t.realized_pnl_usd is not None:
            total += float(t.realized_pnl_usd)
    return total


def compute_equity_usd(
    settings: Settings,
    realized_pnl_usd: float,
    unrealized_pnl_usd: float,
) -> float:
    return settings.initial_margin_usd + realized_pnl_usd + unrealized_pnl_usd


def validate_portfolio_state(
    trades: Iterable[Trade],
    settings: Settings,
    *,
    live_prices: Optional[dict[str, float]] = None,
    unlock_requested: bool = False,
) -> ValidationResult:
    """
    Validates global rules:
      - Market Mode blocks new entries in RANGE/HIGH_VOL
      - Plan drawdown limit blocks new entries
      - Crypto exposure limits
      - Leverage allowed vs used (with optional unlock)
      - Unlock only allowed if equity >= margin*(1+unlock_pct)
    """
    errors: List[str] = []
    warnings: List[str] = []
    locks: List[str] = []

    active_trades = [t for t in trades if t.status in (TradeStatus.ACTIVE, TradeStatus.BE)]
    gross_exposure = compute_portfolio_gross_exposure_usd(active_trades)
    leverage_used = gross_exposure / settings.initial_margin_usd

    # Rule 5: Market mode blocks new entries
    if settings.market_mode in (MarketMode.RANGE, MarketMode.HIGH_VOL):
        locks.append("LOCK_NEW_ENTRIES_MARKET_MODE")

    # Realized/unrealized & equity
    realized = compute_realized_pnl_usd(trades)
    realized_losses_abs = abs(min(0.0, realized))

    if live_prices is None:
        live_prices = {}
    unrealized = compute_portfolio_unrealized_pnl_usd(active_trades, live_prices)
    equity = compute_equity_usd(settings, realized, unrealized)

    # Rule 3: Unlock leverage condition (equity +50% over initial margin)
    unlock_allowed = equity >= settings.initial_margin_usd * (1.0 + settings.unlock_equity_gain_pct)

    if not unlock_allowed:
        locks.append("LOCK_UNLOCK_LEVERAGE_CONDITION_NOT_MET")

    # Rule 2: Leverage cap enforcement
    leverage_cap = settings.max_leverage_available if unlock_requested and unlock_allowed else settings.max_leverage_allowed
    if leverage_used > leverage_cap + 1e-9:
        errors.append(
            f"Leverage cap exceeded: used={leverage_used:.2f}x > allowed={leverage_cap:.2f}x."
        )

    # Rule 4: Plan max loss limit (open risk + realized losses)
    open_risk = compute_portfolio_open_risk_usd(active_trades, settings)
    max_plan_loss = settings.max_plan_drawdown_pct * settings.initial_margin_usd
    if (open_risk + realized_losses_abs) > max_plan_loss + 1e-9:
        locks.append("PAUSED_MAX_PLAN_DRAWDOWN_EXCEEDED")
        errors.append(
            f"PAUSED: open_risk({open_risk:.2f}) + realized_losses({realized_losses_abs:.2f}) "
            f"> max_plan_loss({max_plan_loss:.2f})."
        )

    # Rule 7: Crypto exposure limits based on initial margin (not leverage)
    crypto_exposure = sum(
        t.capital_assigned_usd for t in active_trades if t.asset_class == AssetClass.CRYPTO
    )
    crypto_max = settings.crypto_max_pct_of_margin * settings.initial_margin_usd
    if crypto_exposure > crypto_max + 1e-9:
        errors.append(
            f"Crypto exposure exceeded: crypto_exposure={crypto_exposure:.2f} > "
            f"{settings.crypto_max_pct_of_margin:.0%} of margin ({crypto_max:.2f})."
        )

    # Soft warnings
    if leverage_used > (0.8 * settings.max_leverage_allowed) and not unlock_allowed:
        warnings.append("Leverage usage is high relative to allowed cap (before unlock).")

    return ValidationResult(errors=errors, warnings=warnings, locks=locks)


