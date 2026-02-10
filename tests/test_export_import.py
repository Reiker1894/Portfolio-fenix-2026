import io
import zipfile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.schema import Base
from db.repositories import SettingsRepo, TradesRepo
from core.models import Trade, AssetClass, TradeSource, TradeType, TradeTarget
from core.services.io_export_import import export_all_to_zip_bytes, import_all_from_zip_bytes


def make_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def test_export_import_roundtrip():
    s1 = make_session()

    # seed one trade
    t = Trade(
        ticker="AAPL",
        asset_class=AssetClass.STOCK,
        source=TradeSource.PROPIO,
        trade_type=TradeType.LONG,
        entry=100,
        stop=90,
        be=100,
        capital_assigned_usd=1000,
    )
    t.targets = [TradeTarget(trade_id=t.id, target_name="TF", price=120, size_pct=1.0)]
    TradesRepo(s1).upsert_trade(t)

    z = export_all_to_zip_bytes(s1)

    # import into new DB
    s2 = make_session()
    rep = import_all_from_zip_bytes(s2, z, mode="merge", dry_run=False)
    assert rep.ok
    assert rep.counts["trades"] == 1

    trades2 = TradesRepo(s2).list_trades()
    assert len(trades2) == 1
    assert trades2[0].ticker == "AAPL"
    assert len(trades2[0].targets) == 1

