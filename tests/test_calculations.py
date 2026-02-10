import pytest

from core.calculations import (
    calc_quantity,
    calc_risk_per_share,
    calc_expected_gain_usd,
    calc_trade_metrics,
    calc_unrealized_pnl,
)
from core.models import Trade, TradeTarget, AssetClass, TradeSource, TradeType


def make_trade_long() -> Trade:
    trade = Trade(
        ticker="AAPL",
        asset_class=AssetClass.STOCK,
        source=TradeSource.PROPIO,
        trade_type=TradeType.LONG,
        entry=100.0,
        stop=90.0,
        be=100.0,
        capital_assigned_usd=1000.0,
    )
    trade.targets = [
        TradeTarget(trade_id=trade.id, target_name="T1", price=110.0, size_pct=0.5),
        TradeTarget(trade_id=trade.id, target_name="TF", price=130.0, size_pct=0.5),
    ]
    return trade


def test_quantity():
    assert calc_quantity(1000.0, 100.0) == 10.0


def test_risk_per_share_long():
    assert calc_risk_per_share(TradeType.LONG, 100.0, 90.0) == 10.0


def test_risk_per_share_short():
    assert calc_risk_per_share(TradeType.SHORT, 100.0, 110.0) == 10.0


def test_risk_per_share_invalid_stop():
    with pytest.raises(ValueError):
        calc_risk_per_share(TradeType.LONG, 100.0, 110.0)


def test_expected_gain_multi_target_long():
    qty = 10.0
    targets = [
        TradeTarget(trade_id="x", target_name="T1", price=110.0, size_pct=0.5),
        TradeTarget(trade_id="x", target_name="TF", price=130.0, size_pct=0.5),
    ]
    gain = calc_expected_gain_usd(TradeType.LONG, entry=100.0, targets=targets, quantity=qty)
    # T1: (110-100)*10*0.5 = 50
    # TF: (130-100)*10*0.5 = 150
    assert gain == 200.0


def test_trade_metrics():
    trade = make_trade_long()
    m = calc_trade_metrics(trade)
    assert m.quantity == 10.0
    assert m.risk_per_share == 10.0
    assert m.expected_loss_usd == 100.0
    assert m.expected_gain_usd == 200.0
    assert m.rr_ratio == 2.0


def test_unrealized_pnl_long():
    pnl = calc_unrealized_pnl(TradeType.LONG, entry=100.0, live_price=105.0, quantity=10.0)
    assert pnl == 50.0


def test_unrealized_pnl_short():
    pnl = calc_unrealized_pnl(TradeType.SHORT, entry=100.0, live_price=95.0, quantity=10.0)
    assert pnl == 50.0


