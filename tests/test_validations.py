from core.models import (
    AssetClass,
    MarketMode,
    Settings,
    Trade,
    TradeSource,
    TradeStatus,
    TradeType,
    TradeTarget,
)
from core.validations import validate_trade_setup, validate_portfolio_state


def make_trade(
    *,
    ticker="AAPL",
    asset_class=AssetClass.STOCK,
    source=TradeSource.PROPIO,
    trade_type=TradeType.LONG,
    entry=100.0,
    stop=90.0,
    be=100.0,
    capital=1000.0,
    status=TradeStatus.PLANNED,
):
    t = Trade(
        ticker=ticker,
        asset_class=asset_class,
        source=source,
        trade_type=trade_type,
        entry=entry,
        stop=stop,
        be=be,
        capital_assigned_usd=capital,
        status=status,
    )
    t.targets = [TradeTarget(trade_id=t.id, target_name="TF", price=120.0, size_pct=1.0)]
    return t


def test_rule1_max_risk_per_trade_blocks():
    settings = Settings(initial_margin_usd=1000.0, risk_per_trade_pct=0.20)
    # capital=5000, entry=100 => qty=50, stop=90 => rps=10 => exp_loss=500 > 200 => block
    t = make_trade(capital=5000.0, entry=100.0, stop=90.0)
    res = validate_trade_setup(t, settings)
    assert res.errors, "Should block when expected loss exceeds 20% of margin"


def test_market_mode_locks_new_entries():
    settings = Settings(market_mode=MarketMode.RANGE)
    t = make_trade(status=TradeStatus.ACTIVE)
    res = validate_portfolio_state([t], settings, live_prices={"AAPL": 100.0})
    assert "LOCK_NEW_ENTRIES_MARKET_MODE" in res.locks


def test_unlock_leverage_locked_when_condition_not_met():
    settings = Settings(initial_margin_usd=1000.0, unlock_equity_gain_pct=0.50)
    t = make_trade(status=TradeStatus.ACTIVE, capital=1000.0)
    # no pnl -> equity = 1000, not >= 1500
    res = validate_portfolio_state([t], settings, live_prices={"AAPL": 100.0}, unlock_requested=True)
    assert "LOCK_UNLOCK_LEVERAGE_CONDITION_NOT_MET" in res.locks


def test_unlock_leverage_allowed_when_equity_up_50pct():
    settings = Settings(initial_margin_usd=1000.0, unlock_equity_gain_pct=0.50)
    t = make_trade(status=TradeStatus.ACTIVE, capital=1000.0)
    # price up: entry=100, qty=10, live=150 => unrealized=+500 => equity=1500 => unlock allowed
    res = validate_portfolio_state([t], settings, live_prices={"AAPL": 150.0}, unlock_requested=True)
    assert "LOCK_UNLOCK_LEVERAGE_CONDITION_NOT_MET" not in res.locks


def test_rule7_crypto_exposure_blocks():
    settings = Settings(initial_margin_usd=1000.0, crypto_max_pct_of_margin=0.20)
    # active crypto exposure 300 > 200
    t = make_trade(status=TradeStatus.ACTIVE, asset_class=AssetClass.CRYPTO, capital=300.0, ticker="BTC-USD")
    res = validate_portfolio_state([t], settings, live_prices={"BTC-USD": 50000.0})
    assert res.errors


def test_rule4_pause_when_open_risk_plus_realized_losses_exceeds():
    settings = Settings(initial_margin_usd=1000.0, max_plan_drawdown_pct=0.50)
    # one active trade open risk 400, plus realized losses 200 => total 600 > 500 => pause
    active = make_trade(status=TradeStatus.ACTIVE, capital=4000.0, entry=100.0, stop=90.0)  # qty=40, rps=10 => 400
    closed = make_trade(status=TradeStatus.CLOSED, capital=1000.0)
    closed.realized_pnl_usd = -200.0
    res = validate_portfolio_state([active, closed], settings, live_prices={"AAPL": 100.0})
    assert "PAUSED_MAX_PLAN_DRAWDOWN_EXCEEDED" in res.locks
    assert res.errors

